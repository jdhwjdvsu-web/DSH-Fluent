"""Windows AppContainer executor. No network capabilities, no unrestricted fallback.

Only fresh per-execution directories receive package-SID write access. The copied
interpreter is read/execute only. Process starts suspended and joins a bounded
kill-on-close Job before any generated instruction can execute.
"""
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4
import zipfile


def contained(root, relative, *, exists=False):
    root = Path(root).resolve(strict=True)
    raw = Path(relative)
    if raw.is_absolute() or raw.drive or ':' in str(relative) or '..' in raw.parts:
        raise ValueError('PATH_NOT_ALLOWED')
    target = (root / raw).resolve(strict=exists)
    if target == root or not target.is_relative_to(root):
        raise ValueError('PATH_OUTSIDE_WORKSPACE')
    # Reject reparse points even when they resolve to another in-scope object.
    cursor = root
    for part in raw.parts:
        cursor = cursor / part
        if cursor.exists() and cursor.lstat().st_file_attributes & 0x400:
            raise ValueError('REPARSE_POINT_NOT_ALLOWED')
    return target


def icacls(path, *args):
    result = subprocess.run(['icacls.exe', str(path), *args], capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError('SANDBOX_ACL_FAILED: ' + (result.stdout + result.stderr).decode(errors='replace')[-500:])


def create_work(directory):
    import pywintypes
    import win32file
    import win32security
    security = pywintypes.SECURITY_ATTRIBUTES()
    security.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        'S:(ML;OICI;NW;;;LW)', 1)
    win32file.CreateDirectory(str(Path(directory)), security)
    return Path(directory)


def no_reparse_tree(directory):
    for current, dirs, files in os.walk(directory, followlinks=False):
        for path in [Path(current), *(Path(current) / name for name in dirs + files)]:
            if path.lstat().st_file_attributes & 0x400:
                raise ValueError('REPARSE_POINT_NOT_ALLOWED')


def prepare_runtime(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    base = Path(sys.base_prefix)
    for name in ['python.exe', 'python3.dll', 'python313.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'zlib.dll']:
        shutil.copy2(base / name, directory / name)
    shutil.copytree(base / 'DLLs', directory / 'DLLs', ignore=shutil.ignore_patterns('__pycache__'))
    for dependency in (base / 'Library/bin').glob('*ffi*.dll'):
        shutil.copy2(dependency, directory / 'DLLs' / dependency.name)
    # Standard library only; neither site-packages nor credentials/configs copied.
    with zipfile.ZipFile(directory / 'python313.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in (base / 'Lib').rglob('*.py'):
            relative = path.relative_to(base / 'Lib')
            if any(p in {'site-packages', '__pycache__', 'test', 'tests', 'idlelib', 'tkinter', 'ensurepip'} for p in relative.parts):
                continue
            archive.write(path, str(relative))
    (directory / 'python313._pth').write_text('python313.zip\nDLLs\n.\n', encoding='utf-8')


class STARTUPINFO(C.Structure):
    _fields_ = [('cb', W.DWORD), ('lpReserved', W.LPWSTR), ('lpDesktop', W.LPWSTR), ('lpTitle', W.LPWSTR),
                ('dwX', W.DWORD), ('dwY', W.DWORD), ('dwXSize', W.DWORD), ('dwYSize', W.DWORD),
                ('dwXCountChars', W.DWORD), ('dwYCountChars', W.DWORD), ('dwFillAttribute', W.DWORD),
                ('dwFlags', W.DWORD), ('wShowWindow', W.WORD), ('cbReserved2', W.WORD),
                ('lpReserved2', C.c_void_p), ('hStdInput', W.HANDLE), ('hStdOutput', W.HANDLE), ('hStdError', W.HANDLE)]


class STARTUPINFOEX(C.Structure):
    _fields_ = [('StartupInfo', STARTUPINFO), ('lpAttributeList', C.c_void_p)]


class PROCESS_INFORMATION(C.Structure):
    _fields_ = [('hProcess', W.HANDLE), ('hThread', W.HANDLE), ('dwProcessId', W.DWORD), ('dwThreadId', W.DWORD)]


class SECURITY_CAPABILITIES(C.Structure):
    _fields_ = [('AppContainerSid', C.c_void_p), ('Capabilities', C.c_void_p), ('CapabilityCount', W.DWORD), ('Reserved', W.DWORD)]


def _apis():
    if os.name != 'nt':
        raise RuntimeError('WINDOWS_APPCONTAINER_REQUIRED')
    kernel = C.WinDLL('kernel32', use_last_error=True)
    userenv = C.WinDLL('userenv', use_last_error=True)
    advapi = C.WinDLL('advapi32', use_last_error=True)
    userenv.CreateAppContainerProfile.argtypes = [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p, W.DWORD, C.POINTER(C.c_void_p)]
    userenv.CreateAppContainerProfile.restype = C.c_long
    userenv.DeleteAppContainerProfile.argtypes = [W.LPCWSTR]
    advapi.ConvertSidToStringSidW.argtypes = [C.c_void_p, C.POINTER(W.LPWSTR)]
    kernel.InitializeProcThreadAttributeList.argtypes = [C.c_void_p, W.DWORD, W.DWORD, C.POINTER(C.c_size_t)]
    kernel.UpdateProcThreadAttribute.argtypes = [C.c_void_p, W.DWORD, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_void_p]
    kernel.DeleteProcThreadAttributeList.argtypes = [C.c_void_p]
    kernel.CreateProcessW.argtypes = [W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL, W.DWORD, C.c_void_p, W.LPCWSTR, C.c_void_p, C.POINTER(PROCESS_INFORMATION)]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    kernel.ResumeThread.argtypes = [W.HANDLE]
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.GetExitCodeProcess.argtypes = [W.HANDLE, C.POINTER(W.DWORD)]
    kernel.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
    kernel.LocalFree.argtypes = [C.c_void_p]
    advapi.FreeSid.argtypes = [C.c_void_p]
    return kernel, userenv, advapi


def execute(runtime, work, script='entry.py', *, seconds=20, memory_mb=256, _security_probe_hook=None, _native_argv=None, _read_only=False, _receipt_file=None):
    import win32api
    import win32file
    import pywintypes
    import win32job
    kernel, userenv, advapi = _apis()
    work = Path(work).resolve(strict=True)
    runtime = Path(runtime).resolve(strict=True)
    entry = contained(work, script, exists=True) if _native_argv is None else None
    if _native_argv is not None and (not isinstance(_native_argv,list) or not _native_argv or Path(_native_argv[0]).resolve()!=runtime/'pwsh/pwsh.exe'):
        raise ValueError('ONLY_PRIVATE_NATIVE_PWSH_ALLOWED')
    no_reparse_tree(work)
    no_reparse_tree(runtime)
    if not 1 <= seconds <= 30 or not 64 <= memory_mb <= 512:
        raise ValueError('EXECUTION_BUDGET_NOT_ALLOWED')
    moniker = 'DSH.P3.' + uuid4().hex
    sid = C.c_void_p()
    hr = userenv.CreateAppContainerProfile(moniker, moniker, 'DSH P3 isolated test', None, 0, C.byref(sid))
    if hr < 0:
        raise RuntimeError(f'APPCONTAINER_CREATE_FAILED:{hr}')
    sid_text = W.LPWSTR()
    pi = PROCESS_INFORMATION()
    attr = None
    job = None
    handles = []
    started = time.monotonic()
    try:
        if not advapi.ConvertSidToStringSidW(sid, C.byref(sid_text)):
            raise C.WinError(C.get_last_error())
        package_sid = sid_text.value
        # Each execution SID is unique; no pre-existing loopback exemption or
        # package permission can be inherited by name reuse.
        icacls(runtime, '/grant:r', f'*{package_sid}:(OI)(CI)(RX)', '/T', '/Q')
        if _native_argv is not None:
            # pytest stats its collection root's parent. Metadata/traverse only:
            # no list-directory, file read, write, inheritance or ancestor grants.
            icacls(work.parent, '/grant:r', f'*{package_sid}:(RA,REA,X)', '/Q')
        icacls(work, '/grant:r', f'*{package_sid}:(OI)(CI)('+('RX' if _read_only else 'M')+')', '/T', '/Q')
        import win32security
        sacl = win32security.GetNamedSecurityInfo(str(work), win32security.SE_FILE_OBJECT, 0x10).GetSecurityDescriptorSacl()
        if sacl is None or not any(win32security.ConvertSidToStringSid(sacl.GetAce(i)[2]) == 'S-1-16-4096'
                                   for i in range(sacl.GetAceCount())):
            raise RuntimeError('LOW_INTEGRITY_WORK_DIRECTORY_REQUIRED')
        if _security_probe_hook is not None:
            # Trusted adversarial harness only: install a mirror-targeting
            # junction AFTER ACL setup, so it cannot receive recursive grants.
            _security_probe_hook()
        size = C.c_size_t()
        kernel.InitializeProcThreadAttributeList(None, 2, 0, C.byref(size))
        attr = C.create_string_buffer(size.value)
        if not kernel.InitializeProcThreadAttributeList(attr, 2, 0, C.byref(size)):
            raise C.WinError(C.get_last_error())
        security = SECURITY_CAPABILITIES(sid, None, 0, 0)
        if not kernel.UpdateProcThreadAttribute(attr, 0, 0x20009, C.byref(security), C.sizeof(security), None, None):
            raise C.WinError(C.get_last_error())
        startup = STARTUPINFOEX()
        startup.StartupInfo.cb = C.sizeof(startup)
        startup.StartupInfo.dwFlags = 0x101
        startup.StartupInfo.wShowWindow = 0
        startup.lpAttributeList = C.cast(attr, C.c_void_p)
        sa = pywintypes.SECURITY_ATTRIBUTES()
        sa.bInheritHandle = True
        console = work / ('console-' + uuid4().hex + '.log')
        output = win32file.CreateFile(str(console), 0x40000000, 3, sa, 1, 0x80, None)
        null = win32file.CreateFile('NUL', 0x80000000, 3, sa, 3, 0x80, None)
        handles.extend([output, null])
        inherited = (W.HANDLE * 2)(int(output), int(null))
        if not kernel.UpdateProcThreadAttribute(attr, 0, 0x20002, inherited, C.sizeof(inherited), None, None):
            raise C.WinError(C.get_last_error())
        startup.StartupInfo.hStdOutput = int(output)
        startup.StartupInfo.hStdError = int(output)
        startup.StartupInfo.hStdInput = int(null)
        env = {'SystemRoot': os.environ.get('SystemRoot', 'C:\\Windows'),
               'WINDIR': os.environ.get('SystemRoot', 'C:\\Windows'),
               'TEMP': str(work), 'TMP': str(work), 'USERPROFILE': str(work),
               'LOCALAPPDATA': str(work), 'PATH': str(runtime)+';'+str(runtime/'node')+';'+str(runtime/'pwsh'),
               'PYTHONDONTWRITEBYTECODE':'1','PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1','NO_COLOR':'1','PATHEXT':'.COM;.EXE;.BAT;.CMD'}
        if _native_argv is not None:
            env['PYTEST_ADDOPTS']=__import__('shlex').join(['-c',(work/'pyproject.toml').as_posix(),'--confcutdir='+work.as_posix(),'--rootdir='+work.as_posix()])
        block = C.create_unicode_buffer('\0'.join(f'{key}={value}' for key, value in sorted(env.items())) + '\0\0')
        command = C.create_unicode_buffer(subprocess.list2cmdline(_native_argv or [str(runtime / 'python.exe'), '-I', '-B', '-X', 'utf8', str(entry)]))
        flags = 0x00080000 | 0x00000400 | 0x00000004 | 0x08000000  # EX, unicode, suspended, no window
        if not kernel.CreateProcessW(_native_argv[0] if _native_argv else str(runtime / 'python.exe'), command, None, None, True, flags, block, str(work), C.byref(startup), C.byref(pi)):
            raise C.WinError(C.get_last_error())
        job = win32job.CreateJobObject(None, 'DSH.P3.Job.' + uuid4().hex)
        limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        limits['BasicLimitInformation']['LimitFlags'] = (win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |
            win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS | win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY |
            win32job.JOB_OBJECT_LIMIT_PROCESS_TIME)
        limits['BasicLimitInformation']['ActiveProcessLimit'] = 4
        limits['BasicLimitInformation']['PerProcessUserTimeLimit'] = seconds * 10000000
        limits['ProcessMemoryLimit'] = memory_mb * 1024 * 1024
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
        win32job.AssignProcessToJobObject(job, int(pi.hProcess))
        # Fail closed if the process did not actually get AppContainer identity.
        token = W.HANDLE()
        advapi.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, C.POINTER(W.HANDLE)]
        advapi.GetTokenInformation.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
        try:
            if not advapi.OpenProcessToken(pi.hProcess, 8, C.byref(token)):
                raise C.WinError(C.get_last_error())
            is_app = W.DWORD()
            length = W.DWORD()
            if not advapi.GetTokenInformation(token, 29, C.byref(is_app), C.sizeof(is_app), C.byref(length)) or is_app.value != 1:
                raise RuntimeError('NOT_AN_APPCONTAINER')
        finally:
            if token:
                kernel.CloseHandle(token)
        kernel.ResumeThread(pi.hThread)
        resumed = time.monotonic()
        timed_out = False
        io_exceeded = False
        while kernel.WaitForSingleObject(pi.hProcess, 50) == 0x102:
            accounting = win32job.QueryInformationJobObject(job, win32job.JobObjectBasicAndIoAccountingInformation)
            io_exceeded = accounting['IoInfo']['WriteTransferCount'] > 8 * 1024 * 1024
            timed_out = time.monotonic() - resumed >= seconds
            if timed_out or io_exceeded:
                break
        if timed_out or io_exceeded:
            win32job.TerminateJobObject(job, 1460)
            kernel.WaitForSingleObject(pi.hProcess, 5000)
        code = W.DWORD()
        kernel.GetExitCodeProcess(pi.hProcess, C.byref(code))
        # Closing the job kills even descendants that outlive the first process.
        win32api.CloseHandle(job)
        job = None
        receipt={'exit_code': code.value, 'timeout': timed_out, 'io_budget_exceeded': io_exceeded, 'write_io_monitor_bytes': 8 * 1024 * 1024, 'pid': pi.dwProcessId,
                'appcontainer': True, 'capability_count': 0, 'inherited_handles': 'EXPLICIT_CONSOLE_AND_NUL_ONLY',
                'console_file': str(console),
                'package_sid': package_sid, 'moniker': moniker, 'seconds_limit': seconds,
                'memory_mb': memory_mb, 'active_process_limit': 4,
                'environment_keys': sorted(env), 'elapsed_seconds': round(time.monotonic() - started, 3)}
        if _receipt_file:Path(_receipt_file).write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        return receipt
    finally:
        if _native_argv is not None and sid_text.value:
            icacls(work.parent, '/remove:g', f'*{sid_text.value}', '/Q')
        if pi.hProcess:
            kernel.TerminateProcess(pi.hProcess, 1)  # harmless if already exited
        if job is not None:
            win32api.CloseHandle(job)
        if pi.hThread:
            kernel.CloseHandle(pi.hThread)
        if pi.hProcess:
            kernel.CloseHandle(pi.hProcess)
        if attr is not None:
            kernel.DeleteProcThreadAttributeList(attr)
        for handle in handles:
            handle.Close()
        if sid_text:
            kernel.LocalFree(sid_text)
        if sid:
            advapi.FreeSid(sid)
        userenv.DeleteAppContainerProfile(moniker)
