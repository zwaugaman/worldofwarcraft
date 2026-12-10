package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
)

func TestMapAssetsExcludeExecutablesAndEscapingPaths(t *testing.T) {
	for _, name := range []string{"Wow.exe", "plugin.dll", "../tile.blp", `C:\tile.blp`, "/tile.blp", "world/../tile.blp", "world//tile.blp"} {
		if _, err := assetKey(name); err == nil {
			t.Fatalf("accepted %q", name)
		}
	}
	if got, err := assetKey(`World\Maps\Azeroth\Azeroth_32_48.adt`); err != nil || got != "world/maps/azeroth/azeroth_32_48.adt" {
		t.Fatalf("client path: %q %v", got, err)
	}
	if _, err := region("47:50,30:33"); err != nil {
		t.Fatal(err)
	}
	for _, r := range []string{"-1:1,1:2", "0:64,0:1", "50:47,30:33", "47,30:33"} {
		if _, err := region(r); err == nil {
			t.Fatalf("accepted region %q", r)
		}
	}
}

func TestConcurrentAssetsAreDownloadedOnceAndCached(t *testing.T) {
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.URL.Path != "/World/Some Folder/model.m2" {
			t.Errorf("path %q", r.URL.Path)
		}
		w.Write([]byte("MD20fixture"))
	}))
	defer server.Close()
	s := &remoteSource{base: server.URL, cache: t.TempDir(), paths: map[string]string{"world/some folder/model.m2": "World/Some Folder/model.m2"}, client: server.Client(), locks: map[string]*sync.Mutex{}, files: map[string]download{}, failures: map[string]string{}}
	var wg sync.WaitGroup
	for range 8 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			b, err := s.Read(`World\Some Folder\model.m2`)
			if err != nil || string(b) != "MD20fixture" {
				t.Errorf("read: %s %v", b, err)
			}
		}()
	}
	wg.Wait()
	if calls.Load() != 1 || len(s.files) != 1 {
		t.Fatalf("duplicate downloads: %d, files %d", calls.Load(), len(s.files))
	}
	record := s.files["world/some folder/model.m2"]
	if len(record.SHA256) != 64 || record.Bytes != 11 {
		t.Fatalf("bad manifest record: %+v", record)
	}
	b, err := os.ReadFile(filepath.Join(s.cache, "world/some folder/model.m2"))
	if err != nil || string(b) != "MD20fixture" {
		t.Fatal("cache not written")
	}
	if _, err = s.Read("Wow.exe"); err == nil {
		t.Fatal("executable fetched")
	}
}

func TestIndexCannotRedirectAssetPaths(t *testing.T) {
	s := &remoteSource{paths: map[string]string{"world/tile.blp": "../../outside.blp"}}
	if _, err := s.Read("world/tile.blp"); err == nil {
		t.Fatal("accepted escaping index path")
	}
}

func TestLFSPointerIsNotInstalledAsAsset(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte("version https://git-lfs.github.com/spec/v1\noid sha256:abcdef\n"))
	}))
	defer server.Close()
	s := &remoteSource{client: server.Client()}
	if _, err := s.fetch(server.URL); err == nil || !strings.Contains(err.Error(), "LFS") {
		t.Fatalf("bad pointer: %v", err)
	}
}
