from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

from . import paths


def installer_path():
    root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(paths.base_dir()) / 'dist'
    return root / 'tools' / 'standalone-fomod' / 'StandaloneFomodInstaller.exe'


def begin_import(installer, source, parent):
    folder = Path(mkdtemp(prefix='fomod-', dir=str(parent)))
    try:
        process = subprocess.Popen([str(installer), '--mergenasty', str(source), str(folder)])
    except OSError:
        folder.rmdir()
        raise
    return process, folder


def completed_import(folder, status):
    return status == 0 and sum(
        path.is_file() and path.suffix.lower() in ('.esp', '.esm', '.esl')
        for path in folder.iterdir()
    ) == 1
