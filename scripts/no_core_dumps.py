"""Keep a crashing test browser from writing a core dump.

WebKit's software graphics driver (Mesa llvmpipe) can crash while a page closes: the driver is
unloaded with its threads still running. Nothing fails, but WSL saved each crash as a 3 to 6 GB
file on the Windows drive (2026-12-26), nearly all of it address space WebKit only reserves.

A limit of 0 is not enough: Linux ignores it when dumps are piped to a program, as WSL's are. One
byte is the value it takes as "no dump" (core(5)). Processes started afterwards inherit it, so
call this before launching WebKit.
"""
import resource


def no_core_dumps() -> None:
    hard = resource.getrlimit(resource.RLIMIT_CORE)[1]
    resource.setrlimit(resource.RLIMIT_CORE, (min(1, hard) if hard >= 0 else 1, hard))
