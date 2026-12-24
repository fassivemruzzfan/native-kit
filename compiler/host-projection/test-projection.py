import importlib.util,sys,pathlib
p=pathlib.Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('project',p/'project-host.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
scan=pathlib.Path(sys.argv[1]).resolve()
cases=[
(b'namespace some;\n/// Own this test doc.\n// intervening plain comment\ntest "keep" { assert true }\nfn helper() -> u8 { 2 }\ntest "drop" { assert helper()==2 }\n',[b'/// Own this',b'test "keep"',b'fn helper()'],1),
(b'namespace some;\nfn helper() -> str { "test fake { not a top-level item }" }\nprop "drop" (x:u64) { assert true }\n',[b'fn helper()',b'test fake'],1),
(b'namespace some;\ntest "broken" { unclosed ( }\n',[b'test "broken"'],0),
]
for orig,kept,expected in cases:
    out,spans,status=mod.project(scan,orig)
    assert len(spans)==expected and all(k in out for k in kept) and b'"drop"' not in out and out.count(b'\n')==orig.count(b'\n'),(status,spans,out)
print('3 source projection checks passed')
