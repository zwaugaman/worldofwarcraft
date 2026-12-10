package session
import("testing";"github.com/pthm/leeroy/azsdk/navigation")
type ownedFloorNav struct { navigation.Navigator; floor float32; floorOK bool }
func (n *ownedFloorNav) GetHeight(uint32,float32,float32,float32)(float32,bool){return 88,true}
func (n *ownedFloorNav) FloorHeight(uint32,float32,float32,float32)(float32,bool){return n.floor,n.floorOK}
func TestOwnedStrathCurrentFloor(t *testing.T){
 for _,c:=range []struct{name string;m uint32;x,y,z,f,want float32;known bool}{
 {"Bastion",329,3568,-3069,135,135,135,true},
 {"Login stone",0,3374,-3379,150,145,145,true},
 {"No upward rescue",329,3568,-3069,88,135,88,true},
 {"Other map unchanged",289,3568,-3069,135,135,88,true},
 {"Unknown floor",329,3568,-3069,135,135,88,false},
 }{t.Run(c.name,func(t *testing.T){h,terrain,ok:=movementGroundHeightWithSource(&ownedFloorNav{floor:c.f,floorOK:c.known},c.m,c.x,c.y,c.z);if !ok||terrain||h!=c.want{t.Fatalf("height=%v terrain=%v ok=%v want=%v",h,terrain,ok,c.want)}})}
}
