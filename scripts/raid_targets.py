"""Strict native hostile-target selection for raid progression controllers."""
import math
def hostile_creature(observation, rich, *, excluded_entries=(), minimum_level=70, minimum_z=None):
    """Combat flags alone also occur on friendly pets and summoned totems."""
    if not isinstance(observation,dict) or not isinstance(rich,dict):return False
    if (observation.get('kind')!='creature' or observation.get('guid')!=rich.get('guid') or
        type(observation.get('health')) not in (int,float) or not math.isfinite(observation['health']) or observation['health']<=0 or
        type(observation.get('entry')) is not int or observation['entry'] in excluded_entries or
        type(observation.get('level')) not in (int,float) or not math.isfinite(observation['level']) or observation['level']<minimum_level or
        rich.get('attackable') is not True or rich.get('reaction') not in ('hostile','unfriendly')):
        return False
    position=observation.get('position')
    if minimum_z is not None and (not isinstance(position,dict) or type(position.get('z')) not in (int,float) or not math.isfinite(position['z']) or position['z']<minimum_z):return False
    return True
