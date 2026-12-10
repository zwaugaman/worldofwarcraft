"""Keep native alive observations separate from ordinary combat participation."""
def combat_life(row):
 if not isinstance(row,dict)or type(row.get('alive'))is not bool:return 'unknown'
 if not row['alive']:return 'dead'
 auras=row.get('auras')
 if not isinstance(auras,list)or any(not isinstance(a,dict)or type(a.get('spell'))is not int for a in auras):return 'unknown'
 if any(a['spell']==27827 for a in auras):return 'spirit_of_redemption'
 return 'ordinary_living'
