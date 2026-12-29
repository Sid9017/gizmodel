"""Build an isolated, pinned Hullyeah core and the gizmodel PBR tool."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
REVISION = 'ca18b4f8c5a0f328724ec8fa9ba53ecd50718eca'  # Hullyeah 0.4.0
SOURCE_HASH = 'f32199315cf8187065d27c85aca36cd6a2b4fd60fbf1887bb942ab7d7f28ef5f'


def extract(archive, dest):
    # Only copy Rust source files. Never execute an archive's build scripts.
    with tarfile.open(archive, 'r:gz') as tar:
        for member in tar:
            path = Path(member.name)
            if member.isfile() and path.suffix == '.rs' and path.parts[1:-1] == ('crates', 'hullyeah-core', 'src'):
                (dest / path.name).write_bytes(tar.extractfile(member).read())
    digest = hashlib.sha256()
    for source in sorted(dest.glob('*.rs')):
        digest.update(source.name.encode() + b'\0' + hashlib.sha256(source.read_bytes()).digest())
    if digest.hexdigest() != SOURCE_HASH:
        raise SystemExit('Unexpected Hullyeah sources. Use the pinned v0.4.0 archive.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='offline GitHub source tarball (.tar.gz)')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--test', action='store_true', help='also run core and PBR regression tests')
    args = parser.parse_args()
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)
        src = root / 'src'
        src.mkdir()
        archive = args.archive
        if archive is None:
            archive = root / 'hullyeah.tar.gz'
            url = f'https://codeload.github.com/wrong-nebula/hullyeah/tar.gz/{REVISION}'
            with urllib.request.urlopen(url, timeout=60) as response:
                archive.write_bytes(response.read())
        extract(archive, src)
        with (HERE / 'hullyeah.patch').open('rb') as patch:
            subprocess.run(['patch', '-s', '-p1'], stdin=patch, cwd=root, check=True)
        rust = ['rustc', '--edition', '2021', '-O']
        core = ['--crate-name', 'hullyeah_core', str(src / 'lib.rs')]
        library = root / 'libhullyeah_core.rlib'
        subprocess.run([*rust, *core, '--crate-type', 'rlib', '-o', library], check=True)
        exe = root / 'gizmodel-pbr'
        subprocess.run([*rust, HERE / 'main.rs', '--extern', f'hullyeah_core={library}', '-o', exe], check=True)
        if args.test:
            subprocess.run([*rust, *core, '--test', '-o', root / 'core-tests'], check=True)
            subprocess.run([root / 'core-tests'], cwd=root, check=True)
            subprocess.run([sys.executable, '-I', HERE / 'test_pbr.py', exe], cwd=root, check=True)
        exe.replace(output)


if __name__ == '__main__':
    main()
