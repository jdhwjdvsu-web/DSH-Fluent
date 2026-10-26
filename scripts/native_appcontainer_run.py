"""Trusted adapter for native ctx.sandbox argv. Uses the existing P3 executor."""
import sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from dsh_simulation_agent.p3.sandbox import execute
try:
    spec=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    work=Path(spec['workspace']).resolve(strict=True)
    if not work.is_relative_to(ROOT.parent/'dev'):raise ValueError('UNOWNED_NATIVE_WORKSPACE')
    cwd=Path.cwd().resolve(strict=True)
    if not cwd.is_relative_to(work):raise ValueError('NATIVE_CWD_OUTSIDE_CHECKOUT')
    argv=spec['argv']
    if len(argv)!=6 or argv[1:5]!=['-NoLogo','-NoProfile','-NonInteractive','-Command']:raise ValueError('NATIVE_PWSH_ARGV_CHANGED')
    # PowerShell traverses every physical drive ancestor while resolving PWD.
    # A private native PSDrive starts at the authorized root; no ancestor ACEs
    # or filesystem permissions outside this checkout are expanded.
    escaped=str(work).replace("'","''");relative=str(cwd.relative_to(work)).replace("'","''")
    argv=[*argv[:-1],"New-PSDrive -Name DSH -PSProvider FileSystem -Root '"+escaped+"' -ErrorAction Stop | Out-Null; Set-Location -LiteralPath 'DSH:\\"+relative+"' -ErrorAction Stop; "+argv[-1]]
    assets=json.loads((ROOT.parent/'runtime-assets.json').read_text(encoding='utf-8'))
    result=execute(Path(assets['execution_runtime']),work,seconds=30,memory_mb=512,
        _native_argv=argv,_read_only=spec['mode']=='read-only',_receipt_file=spec['receipt'])
    sys.stdout.buffer.write(Path(result['console_file']).read_bytes());sys.stdout.flush()
    if result['timeout'] or result['io_budget_exceeded']:raise SystemExit(124)
    raise SystemExit(result['exit_code'] if result['exit_code']<256 else 1)
except SystemExit:raise
except BaseException as e:
    print('NATIVE_APPCONTAINER_RUNNER_FAILURE: '+type(e).__name__+': '+str(e),file=sys.stderr)
    raise SystemExit(125)
