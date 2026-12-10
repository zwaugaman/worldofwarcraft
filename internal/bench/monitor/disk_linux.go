package monitor

import "syscall"

func diskUsage() (used, total float64) {
	var fs syscall.Statfs_t
	if syscall.Statfs("/", &fs) == nil {
		total = float64(fs.Blocks) * float64(fs.Bsize)
		used = total - float64(fs.Bavail)*float64(fs.Bsize)
	}
	return used, total
}
