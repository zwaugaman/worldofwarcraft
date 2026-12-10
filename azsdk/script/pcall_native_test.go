package script

import (
	"fmt"
	"testing"
	"time"

	lua "github.com/yuin/gopher-lua"
)

// These fixtures deliberately use Go-backed exports. A Lua mock of spells.cast
// already supplies the Lua coroutine root that hid the production failure.
func requireProtectedNative(t *testing.T, e *Engine, namespace, name string) {
	t.Helper()
	value := e.L.GetGlobal(name)
	if namespace != "" {
		value = e.L.GetField(e.L.GetGlobal(namespace), name)
	}
	fn, ok := value.(*lua.LFunction)
	if !ok || !fn.IsG {
		t.Fatalf("%s.%s must be a real Go-backed export, got %v", namespace, name, value)
	}
}

func protectedNativeEval(t *testing.T, e *Engine, code string) any {
	t.Helper()
	value, err := e.Eval(code)
	if err != nil {
		t.Fatalf("eval: %v", err)
	}
	return value
}

func requireProtectedNativeDone(t *testing.T, e *Engine, count int) {
	t.Helper()
	tasks := e.TasksHeld()
	if len(tasks) != count {
		t.Fatalf("tasks: got %+v, want %d completed tasks", tasks, count)
	}
	for _, task := range tasks {
		if task.State != "done" {
			t.Fatalf("task did not complete: %+v", task)
		}
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	if len(e.byThread) != 0 {
		t.Fatalf("completed protected calls retained %d adopted threads", len(e.byThread))
	}
}

func TestProtectedNativeRequestHandle(t *testing.T) {
	for _, mode := range []string{"main_pcall_control", "task_pcall", "task_xpcall"} {
		t.Run(mode, func(t *testing.T) {
			e := NewEngine(nolog, nil)
			t.Cleanup(e.Close)
			calls := 0
			var gotSpell uint32
			var gotTarget uint64
			e.Func("spells.cast", "(spell, target) → Request", "native request fixture", func(spell uint32, target uint64) map[string]any {
				calls++
				gotSpell, gotTarget = spell, target
				return e.Reqs.Start(Spec{Op: "spells.cast", Args: map[string]any{"spell": spell, "target": target}, Timeout: time.Minute})
			})
			requireProtectedNative(t, e, "spells", "cast")
			call := `pcall(spells.cast, 48161, "17379391229720003283")`
			if mode == "task_xpcall" {
				call = `xpcall(spells.cast, function(err) handler_calls = handler_calls + 1; return err end, 48161, "17379391229720003283")`
			}
			body := `local function pack(...) return {n=select("#", ...), ...} end; capture=pack(` + call + `)`
			if mode != "main_pcall_control" {
				body = `task.spawn("native-request", function() ` + body + ` end)`
			}
			protectedNativeEval(t, e, `handler_calls=0; `+body)
			e.CallTick()
			// Check the side effect independently, even when capture is broken.
			if calls != 1 || gotSpell != 48161 || gotTarget != uint64(17379391229720003283) {
				t.Fatalf("submission: calls=%d spell=%d target=%d", calls, gotSpell, gotTarget)
			}
			if result := e.Reqs.Result(1); result == nil || result["pending"] != true || result["op"] != "spells.cast" {
				t.Fatalf("the submitted request must exist independently of pcall capture: %v", result)
			}
			if got := protectedNativeEval(t, e, `return capture.n==2 and capture[1]==true and type(capture[2])=="table" and capture[2].id==1 and capture[2].op=="spells.cast" and capture[2].pending==true and capture[2].ok==nil and handler_calls==0`); got != true {
				t.Fatalf("lost native request return after one submission: %v", protectedNativeEval(t, e, `return capture`))
			}
			if mode != "main_pcall_control" {
				requireProtectedNativeDone(t, e, 1)
			}
		})
	}
}

func TestProtectedNativeReturnArity(t *testing.T) {
	for _, mode := range []string{"main_pcall_control", "main_xpcall_control", "task_pcall", "task_xpcall", "task_pcall_lua_control", "task_xpcall_lua_control"} {
		t.Run(mode, func(t *testing.T) {
			e := NewEngine(nolog, nil)
			t.Cleanup(e.Close)
			e.Func("probe.values", "() → any", "native multiple returns", func() (bool, int, error) { return false, 7, nil })
			requireProtectedNative(t, e, "probe", "values")
			call := `pcall(probe.values)`
			if mode == "main_xpcall_control" || mode == "task_xpcall" {
				call = `xpcall(probe.values, function(err) error(err) end)`
			}
			if mode == "task_pcall_lua_control" {
				call = `pcall(function() return false,7,nil end)`
			} else if mode == "task_xpcall_lua_control" {
				call = `xpcall(function() return false,7,nil end, function(err) error(err) end)`
			}
			body := `local function pack(...) return {n=select("#", ...), ...} end
  local r=pack(` + call + `)
  assert(r.n==4 and r[1]==true and r[2]==false and r[3]==7 and r[4]==nil, "native return arity/false/nil changed")`
			inTask := mode != "main_pcall_control" && mode != "main_xpcall_control"
			if inTask {
				body = `task.spawn("native-values", function() ` + body + ` end)`
			}
			protectedNativeEval(t, e, body)
			e.CallTick()
			if inTask {
				requireProtectedNativeDone(t, e, 1)
			}
		})
	}
	for _, mode := range []string{"pcall", "xpcall"} {
		for _, args := range []string{"", "nil", "nil, false, token, nil"} {
			t.Run(mode+"_arguments_"+args, func(t *testing.T) {
				e := NewEngine(nolog, nil)
				t.Cleanup(e.Close)
				e.set("probe.echo", func(L *lua.LState) int {
					n := L.GetTop()
					for i := 1; i <= n; i++ {
						L.Push(L.Get(i))
					}
					return n
				})
				requireProtectedNative(t, e, "probe", "echo")
				call := mode + `(probe.echo`
				if mode == "xpcall" {
					call += `, function(err) error(err) end`
				}
				if args != "" {
					call += `, ` + args
				}
				call += `)`
				protectedNativeEval(t, e, `task.spawn("native-echo", function()
  local function pack(...) return {n=select("#", ...), ...} end
  local token={identity=true}
  local expected=pack(`+args+`)
  local actual=pack(`+call+`)
  assert(actual[1]==true and actual.n==expected.n+1, "native argument/result count changed")
  for i=1,expected.n do assert(actual[i+1]==expected[i], "native value or table identity changed") end
end)`)
				e.CallTick()
				requireProtectedNativeDone(t, e, 1)
			})
		}
	}
}

func TestProtectedNativeErrors(t *testing.T) {
	for _, mode := range []string{"pcall", "xpcall"} {
		for _, kind := range []string{"table", "nil", "false", "panic", "arguments"} {
			t.Run(mode+"_"+kind, func(t *testing.T) {
				e := NewEngine(nolog, nil)
				t.Cleanup(e.Close)
				calls, handled := 0, 0
				sentinel := e.L.NewTable()
				sentinel.RawSetString("kind", lua.LString("native_error"))
				var raised lua.LValue = sentinel
				if kind == "nil" {
					raised = lua.LNil
				} else if kind == "false" {
					raised = lua.LFalse
				}
				e.set("probe.fail", func(L *lua.LState) int {
					calls++
					L.Error(raised, 0)
					return 0
				})
				e.Func("probe.panic", "() → any", "native panic fixture", func() { calls++; panic("native_failure") })
				e.Func("probe.argument", "(value) → number", "native argument validation", func(value uint32) uint32 { calls++; return value })
				e.set("probe.handle", func(L *lua.LState) int {
					handled++
					if L.GetTop() != 1 {
						L.RaiseError("handler expected one error argument, got %d", L.GetTop())
					}
					if kind == "panic" || kind == "arguments" {
						if _, ok := L.Get(1).(lua.LString); !ok {
							L.RaiseError("expected native error string, got %s", L.Get(1).Type())
						}
					} else if L.Get(1) != raised {
						L.RaiseError("native error identity changed")
					}
					L.Push(sentinel)
					return 1
				})
				for _, name := range []string{"fail", "panic", "argument", "handle"} {
					requireProtectedNative(t, e, "probe", name)
				}
				fn, args := "probe.fail", ""
				if kind == "panic" {
					fn = "probe.panic"
				} else if kind == "arguments" {
					fn, args = "probe.argument", `, "invalid_number"`
				}
				call := mode + "(" + fn
				if mode == "xpcall" {
					call += ", probe.handle"
				}
				call += args + ")"
				e.L.SetGlobal("error_sentinel", sentinel)
				protectedNativeEval(t, e, `task.spawn("native-error", function()
  local function pack(...) return {n=select("#", ...), ...} end
  captured_error=pack(`+call+`)
end)`)
				e.CallTick()
				wantCalls := 1
				if kind == "arguments" {
					wantCalls = 0
				}
				if calls != wantCalls {
					t.Fatalf("native side effect calls=%d, want %d", calls, wantCalls)
				}
				wantHandled := 0
				if mode == "xpcall" {
					wantHandled = 1
				}
				if handled != wantHandled {
					t.Fatalf("handler calls=%d, want %d", handled, wantHandled)
				}
				expect := "error_sentinel"
				if mode == "pcall" && kind == "nil" {
					expect = "nil"
				} else if mode == "pcall" && kind == "false" {
					expect = "false"
				}
				check := `captured_error.n==2 and captured_error[1]==false and captured_error[2]==` + expect
				if mode == "pcall" && (kind == "panic" || kind == "arguments") {
					needle := "probe.argument"
					if kind == "panic" {
						needle = "native_failure"
					}
					check = fmt.Sprintf(`captured_error.n==2 and captured_error[1]==false and type(captured_error[2])=="string" and string.find(captured_error[2],%q,1,true)~=nil`, needle)
				}
				if got := protectedNativeEval(t, e, "return "+check); got != true {
					t.Fatalf("native protected error changed: %v", protectedNativeEval(t, e, `return captured_error`))
				}
				requireProtectedNativeDone(t, e, 1)
			})
		}
	}
}

func TestProtectedNativeWaitAndRequest(t *testing.T) {
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	calls := 0
	e.Func("probe.request", "() → Request", "native request fixture", func() map[string]any {
		calls++
		return e.Reqs.Start(Spec{Op: "probe.request", Timeout: time.Minute})
	})
	requireProtectedNative(t, e, "probe", "request")
	requireProtectedNative(t, e, "", "wait")
	protectedNativeEval(t, e, `task.spawn("native-waits", function()
  local function pack(...) return {n=select("#", ...), ...} end
  local owner=task.current()
  local waited=pack(pcall(wait,0))
  assert(waited.n==1 and waited[1]==true, "native wait must return success without a fabricated nil")
  assert(task.current()==owner, "native wait lost task ownership")
  local ok, request=pcall(probe.request)
  assert(ok and request.id==1 and request.pending, "native request handle lost after wait")
  local ready, result=pcall(await,request,30)
  assert(ready and result.id==request.id and result.ok and result.data==42, "await returned the wrong request")
  request_resumed=true
  local event_ok,event=xpcall(events.wait,function(err) error(err) end,"native_event",30)
  assert(event_ok and event.type=="native_event" and event.data.value==7, "protected event handoff lost")
  local timed=pack(pcall(events.wait,"never",-1))
  assert(timed.n==2 and timed[1]==true and timed[2]==nil, "event timeout must retain its explicit nil")
  assert(task.current()==owner, "protected waits lost task ownership")
end)`)
	e.CallTick()
	e.CallTick()
	if calls != 1 {
		t.Fatalf("native request after direct wait: calls=%d tasks=%+v", calls, e.TasksHeld())
	}
	e.Reqs.Resolve(1, Ok(42))
	e.CallTick()
	if got := protectedNativeEval(t, e, `return request_resumed`); got != true {
		t.Fatalf("request did not resume: %+v", e.TasksHeld())
	}
	e.Emit("native_event", map[string]any{"value": 7})
	e.CallTick()
	e.CallTick()
	requireProtectedNativeDone(t, e, 1)
}

func TestProtectedNativeNestedInterleaved(t *testing.T) {
	e := NewEngine(nolog, nil)
	t.Cleanup(e.Close)
	e.Func("probe.request", "(label) → Request", "native request fixture", func(label string) map[string]any {
		return e.Reqs.Start(Spec{Op: "probe.request", Args: map[string]any{"label": label}, Timeout: time.Minute})
	})
	requireProtectedNative(t, e, "probe", "request")
	protectedNativeEval(t, e, `
  completed={}
  for _,label in ipairs({"first","second"}) do
    task.spawn(label,function(label)
      local ok,value=pcall(function()
        local inner,request=xpcall(probe.request,function(err) error(err) end,label)
        assert(inner and request.pending, "nested native request handle lost")
        local resumed,result=pcall(await,request,30)
        assert(resumed and result.ok and result.data==label and result.args.label==label, "another task's result leaked")
        return result.data
      end)
      assert(ok and value==label, "nested protected result lost")
      completed[label]=value
    end,label)
  end`)
	e.CallTick()
	if e.Reqs.Result(1) == nil || e.Reqs.Result(2) == nil {
		t.Fatalf("nested requests not submitted: %+v", e.TasksHeld())
	}
	e.Reqs.Resolve(2, Ok("second"))
	e.CallTick()
	if got := protectedNativeEval(t, e, `return completed.second=="second" and completed.first==nil`); got != true {
		t.Fatalf("out-of-order result resumed the wrong task: %+v", e.TasksHeld())
	}
	e.Reqs.Resolve(1, Ok("first"))
	e.CallTick()
	if got := protectedNativeEval(t, e, `return completed.first=="first" and completed.second=="second"`); got != true {
		t.Fatalf("nested result handoff failed: %+v", e.TasksHeld())
	}
	requireProtectedNativeDone(t, e, 2)
}
