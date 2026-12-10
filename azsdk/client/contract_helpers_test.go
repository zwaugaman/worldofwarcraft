package client

import (
	"bytes"
	"go/ast"
	"go/constant"
	"go/format"
	"go/parser"
	"go/token"
	"go/types"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
)

// An explicitly supplied source is required. Standalone SDK users may omit the optional checkout.
func azerothCoreFile(t *testing.T, path string) []byte {
	t.Helper()
	root := os.Getenv("LEEROY_AZEROTHCORE_SOURCE")
	explicit := root != ""
	if !explicit {
		root = "../../server/azerothcore"
	}
	file := filepath.Join(root, filepath.FromSlash(path))
	data, err := os.ReadFile(file)
	if os.IsNotExist(err) && !explicit {
		t.Skip("optional AzerothCore source is absent; set LEEROY_AZEROTHCORE_SOURCE to require it")
	}
	if err != nil {
		t.Fatalf("required AzerothCore source %s: %v", file, err)
	}
	return data
}

// The checked C++ enums use integer expressions shared with Go, including references to previous enum entries.
func azerothCoreConstants(t *testing.T, data []byte) map[string]uint64 {
	t.Helper()
	pkg := types.NewPackage("azerothcore", "azerothcore")
	fset := token.NewFileSet()
	entries := regexp.MustCompile(`(?m)^\s*([A-Z][A-Z0-9_]+)\s*=\s*([^,\r\n]+)`)
	values := map[string]uint64{}
	for _, match := range entries.FindAllSubmatch(data, -1) {
		name := string(match[1])
		expr := strings.TrimSpace(strings.SplitN(string(match[2]), "//", 2)[0])
		value, err := types.Eval(fset, pkg, token.NoPos, expr)
		if err != nil {
			t.Fatalf("AzerothCore %s = %s: %v", name, expr, err)
		}
		if value.Value == nil || value.Value.Kind() != constant.Int {
			t.Fatalf("AzerothCore %s is not an integer constant: %s", name, expr)
		}
		n, ok := constant.Uint64Val(value.Value)
		if !ok {
			t.Fatalf("AzerothCore %s is not an unsigned integer: %s", name, expr)
		}
		values[name] = n
		pkg.Scope().Insert(types.NewConst(token.NoPos, pkg, name, value.Type, value.Value))
	}
	if len(values) == 0 {
		t.Fatal("no AzerothCore enum definitions found")
	}
	return values
}

func azerothCoreEnum(t *testing.T, data []byte, name string) map[string]uint64 {
	t.Helper()
	start := regexp.MustCompile(`\benum\s+` + regexp.QuoteMeta(name) + `\b[^{}]*\{`).FindIndex(data)
	if start == nil {
		t.Fatalf("AzerothCore enum %s is missing", name)
	}
	body := data[start[1]:]
	end := bytes.IndexByte(body, '}')
	if end < 0 {
		t.Fatalf("AzerothCore enum %s is incomplete", name)
	}
	if implicit := regexp.MustCompile(`(?m)^\s*([A-Z][A-Z0-9_]+)\s*(?:,|$)`).FindSubmatch(body[:end]); implicit != nil {
		t.Fatalf("AzerothCore enum %s uses an implicit value for %s; update the enum comparison", name, implicit[1])
	}
	return azerothCoreConstants(t, body[:end])
}

type sdkContractConstant struct {
	name, file string
	value      uint64
}

// Parse Go declarations, so multiline declarations, decimal literals and comments cannot escape the check.
func sdkContractConstants(t *testing.T, selectName func(string) bool) []sdkContractConstant {
	t.Helper()
	var out []sdkContractConstant
	fset := token.NewFileSet()
	for _, dir := range []string{".", "../session"} {
		files, err := filepath.Glob(filepath.Join(dir, "*.go"))
		if err != nil {
			t.Fatal(err)
		}
		for _, file := range files {
			if strings.HasSuffix(file, "_test.go") {
				continue
			}
			parsed, err := parser.ParseFile(fset, file, nil, 0)
			if err != nil {
				t.Fatal(err)
			}
			ast.Inspect(parsed, func(node ast.Node) bool {
				group, ok := node.(*ast.GenDecl)
				if !ok || group.Tok != token.CONST {
					return true
				}
				for _, spec := range group.Specs {
					value := spec.(*ast.ValueSpec)
					for i, ident := range value.Names {
						if !selectName(ident.Name) {
							continue
						}
						if i >= len(value.Values) {
							t.Fatalf("%s: checked constant %s needs an explicit value", file, ident.Name)
						}
						var expression bytes.Buffer
						if err := format.Node(&expression, fset, value.Values[i]); err != nil {
							t.Fatal(err)
						}
						v, err := types.Eval(fset, nil, token.NoPos, expression.String())
						if err != nil {
							t.Fatalf("%s: checked constant %s: %v", file, ident.Name, err)
						}
						if v.Value == nil || v.Value.Kind() != constant.Int {
							t.Fatalf("%s: checked constant %s is not an integer", file, ident.Name)
						}
						n, ok := constant.Uint64Val(v.Value)
						if !ok {
							t.Fatalf("%s: checked constant %s is not an unsigned integer", file, ident.Name)
						}
						out = append(out, sdkContractConstant{ident.Name, file, n})
					}
				}
				return false
			})
		}
	}
	return out
}

func sdkStringMap(t *testing.T, file, name string) map[uint64]string {
	t.Helper()
	parsed, err := parser.ParseFile(token.NewFileSet(), file, nil, 0)
	if err != nil {
		t.Fatal(err)
	}
	out := map[uint64]string{}
	ast.Inspect(parsed, func(node ast.Node) bool {
		var value ast.Expr
		switch spec := node.(type) {
		case *ast.ValueSpec:
			if len(spec.Names) == 1 && spec.Names[0].Name == name && len(spec.Values) == 1 {
				value = spec.Values[0]
			}
		case *ast.AssignStmt:
			if len(spec.Lhs) == 1 && len(spec.Rhs) == 1 {
				if ident, ok := spec.Lhs[0].(*ast.Ident); ok && ident.Name == name {
					value = spec.Rhs[0]
				}
			}
		}
		if value == nil {
			return true
		}
		literal, ok := value.(*ast.CompositeLit)
		if !ok {
			t.Fatalf("%s: %s is no longer a map literal", file, name)
		}
		for _, element := range literal.Elts {
			entry := element.(*ast.KeyValueExpr)
			key := entry.Key.(*ast.BasicLit)
			text := entry.Value.(*ast.BasicLit)
			n, err := strconv.ParseUint(key.Value, 0, 64)
			if err != nil {
				t.Fatal(err)
			}
			s, err := strconv.Unquote(text.Value)
			if err != nil {
				t.Fatal(err)
			}
			out[n] = s
		}
		return false
	})
	if len(out) == 0 {
		t.Fatalf("%s: map %s has no entries", file, name)
	}
	return out
}
