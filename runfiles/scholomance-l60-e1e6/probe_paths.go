package main
import("context";"fmt";"os";"time";p "github.com/pthm/leeroy/azsdk/navigation")
func main(){s:=p.NewEmbeddedNavigator("C:/Users/zwaug/Documents/Repos/worldofwarcraft/data"); cases:=[][2]p.Point3D{{{X:250.77159118652344,Y:41.012752532958984,Z:115.74869537353516},{X:258.20001220703125,Y:59.5,Z:110}},{{X:249.97018432617188,Y:40.7456169128418,Z:115.74869537353516},{X:258.20001220703125,Y:59.5,Z:110}}};bad:=false
for _,q:=range cases{ctx,cancel:=context.WithTimeout(context.Background(),15*time.Second);r,e:=s.FindPathContext(ctx,289,q[0],q[1]);cancel();if e!=nil{fmt.Printf("FAIL %+v -> %+v: %v\n",q[0],q[1],e);bad=true}else{fmt.Printf("PASS %+v -> %+v points=%d\n",q[0],q[1],len(r.Points));fmt.Printf("found=%v collision=%+v\n",r.Found,r.Collision);if !r.Found || r.Collision==nil || r.Collision.State!="clear" {bad=true}}}
if bad{os.Exit(1)}}
