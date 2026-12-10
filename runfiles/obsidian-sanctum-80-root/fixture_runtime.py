"""Small offline Lua5.1 fixture runner; never exposes game APIs or a game socket."""
from pathlib import Path
import sys


SANDBOX='''-- fixture sandbox: no inherited game APIs
local function fixture_environment()
 local safe={assert=assert,error=error,ipairs=ipairs,pairs=pairs,next=next,pcall=pcall,xpcall=xpcall,unpack=unpack,select=select,tonumber=tonumber,tostring=tostring,type=type,getmetatable=getmetatable,setmetatable=setmetatable,math=math,string=string,table=table,coroutine=coroutine}
 return setmetatable({}, {__index=function(_,key)
  if type(key)=='string' and string.sub(key,1,8)=='sanctum_' then return nil end
  if safe[key]~=nil then return safe[key] end
  error('Unstubbed fixture global: '..tostring(key))
 end})
end
'''


def seal(code):
    if code.startswith('-- fixture sandbox:'):return code
    code=code.replace('setmetatable({}, {__index=_G})','fixture_environment()')
    if '__index=_G' in code:raise ValueError('Unsealed game-global fallback remains')
    return SANDBOX+code


def execute(code):
    sys.path.insert(0,str(Path(__file__).resolve().parent/'offline-lua'))
    from lupa.lua51 import LuaRuntime,lua_type
    lua=LuaRuntime(unpack_returned_tuples=True)
    def convert(value):
        if lua_type(value)!='table':return value
        keys=list(value.keys())
        if keys and all(type(k) in (int,float) and int(k)==k for k in keys) and sorted(keys)==list(range(1,len(keys)+1)):
            return [convert(value[i]) for i in range(1,len(keys)+1)]
        return {k:convert(value[k]) for k in keys}
    return convert(lua.execute(seal(code)))
