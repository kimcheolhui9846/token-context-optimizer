import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import b7_runtime_packages as rp

WIN, LX, MUSL, WASM = ('@img/sharp-win32-x64', '@img/sharp-linux-x64',
                       '@img/sharp-linuxmusl-x64', '@img/sharp-wasm32')
LV = '@img/sharp-libvips-linux-x64'
MLV = '@img/sharp-libvips-linuxmusl-x64'
DEPS = {'sharp': ['detect-libc'], 'detect-libc': [], 'tesseract.js': ['bmp-js'],
        'bmp-js': ['is-url'], 'is-url': []}
NATIVE_OTHER = {LX, LV, MUSL, MLV}


def files(name):
    return {'package.json': json.dumps({'name': name, 'version': '1.0.0'}).encode(),
            'README.md': f'inert readme for {name}\n'.encode(),
            'data/marker.txt': f'inert marker {name}\n'.encode()}


def tree_digest(tree):
    h = hashlib.sha256()
    for rel in sorted(tree, key=lambda n: n.encode('utf-8')):
        h.update(rel.encode('utf-8') + b'\0' + hashlib.sha256(tree[rel]).digest())
    return h.hexdigest()


def lock_for(opts):
    names = set(DEPS) | set(opts) | ({LV} if LX in opts else set())
    if MUSL in opts:
        names.add(MLV)
    if WASM in opts:
        names.update(('@emnapi/runtime', 'tslib'))
    pk = {'': {'dependencies': {'sharp': '1.0.0', 'tesseract.js': '1.0.0'}}}
    for n in names:
        e = {'version': '1.0.0'}
        if DEPS.get(n):
            e['dependencies'] = {d: '1.0.0' for d in DEPS[n]}
        o = {x: '1.0.0' for x in opts} if n == 'sharp' else ({LV: '1.0.0'} if n == LX else {})
        if n == MUSL:
            o = {MLV: '1.0.0'}
        if n == WASM:
            e['dependencies'] = {'@emnapi/runtime': '1.0.0'}
        if n == '@emnapi/runtime':
            e['dependencies'] = {'tslib': '1.0.0'}
        if o:
            e['optionalDependencies'] = o
        if n in opts or n == LV:
            e['optional'] = True
        pk['node_modules/' + n] = e
    return pk


class RuntimePackageFixtures(unittest.TestCase):
    def world(self, opts, skip=()):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lock, modules, pins = lock_for(opts), tmp / 'node_modules', {}
        for key in lock:
            if not key:
                continue
            n = key[len('node_modules/'):]
            tree = files(n)
            pins[n] = tree_digest(tree)
            if n in skip:
                continue
            for rel, data in tree.items():
                p = modules / n / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
        return modules, lock, pins

    def ok(self, w, plat='win32', arch='x64', libc=''):
        rp.verify_packages(w[0], w[1], w[2], plat, arch, libc)

    def bad(self, w, plat='win32', arch='x64', libc=''):
        with self.assertRaises((ValueError, OSError)):
            rp.verify_packages(w[0], w[1], w[2], plat, arch, libc)

    def test_windows_selection(self):
        self.ok(self.world({WIN}))
        self.ok(self.world({WIN, LX, LV, MUSL}, skip=NATIVE_OTHER))
        self.bad(self.world({WIN}, skip={WIN}))

    def test_linux_native_and_wrong_native(self):
        opts = {WIN, LX, LV, MUSL}
        self.ok(self.world(opts, skip={WIN, MUSL}), 'linux', 'x64', 'glibc')
        self.ok(self.world(opts, skip={WIN, LX, LV}), 'linux', 'x64', 'musl')
        for label, skip, libc in (('no native', {WIN, MUSL, LX}, 'glibc'),
                                  ('no libvips', {WIN, MUSL, LV}, 'glibc'),
                                  ('musl absent', {WIN, LX, LV, MUSL}, 'musl'),
                                  ('only windows native', NATIVE_OTHER, 'glibc')):
            with self.subTest(label):
                self.bad(self.world(opts, skip=skip), 'linux', 'x64', libc)
        with self.subTest('linux native on windows'):
            self.bad(self.world(opts, skip={WIN, MUSL}), 'win32', 'x64', '')

    def test_wasm_fallback(self):
        opts = {WIN, LX, LV, WASM}
        self.ok(self.world(opts, skip={WIN, LX, LV}), 'darwin', 'arm64', '')
        self.bad(self.world(opts, skip={WIN, LX, LV, WASM}), 'darwin', 'arm64', '')

    def test_wasm_needs_its_transitive_runtime(self):
        self.bad(self.world({WASM}, skip={'tslib'}))

    def test_nested_lock_is_unsupported(self):
        w = self.world({WIN})
        w[1]['node_modules/sharp/node_modules/nested'] = {'version': '1.0.0'}
        self.bad(w)

    def test_mandatory_dependencies(self):
        for missing in ('detect-libc', 'is-url', 'bmp-js', 'tesseract.js', 'sharp'):
            with self.subTest(missing):
                self.bad(self.world({WIN}, skip={missing}))

    def test_unselected_optional_may_be_absent_but_must_match_if_installed(self):
        opts = {WIN, LX, LV, MUSL}
        self.ok(self.world(opts, skip=NATIVE_OTHER))
        w = self.world(opts)
        self.ok(w)
        (w[0] / LX / 'data/marker.txt').write_bytes(b'changed')
        self.bad(w)

    def test_flat_scope_layout(self):
        w = self.world({WIN})
        (w[0] / '@img' / 'node_modules').mkdir()
        self.bad(w)

    def test_wrong_pin(self):
        w = self.world({WIN})
        w[2]['sharp'] = '0' * 64
        self.bad(w)

    def test_inert_tree_tampering(self):
        def edit(p): (p / 'data/marker.txt').write_bytes(b'changed')
        def add(p): (p / 'extra.txt').write_bytes(b'extra')
        def rm(p): (p / 'README.md').unlink()
        def nest(p):
            (p / 'node_modules' / 'sample').mkdir(parents=True)
            (p / 'node_modules' / 'sample' / 'README.md').write_bytes(b'n')
        for pkg in ('sharp', WIN):
            for label, mutate in (('changed', edit), ('extra', add),
                                  ('missing', rm), ('nested', nest)):
                with self.subTest(pkg=pkg, case=label):
                    w = self.world({WIN})
                    mutate(w[0] / pkg)
                    self.bad(w)

    def test_linked_directory_rejected(self):
        w = self.world({WIN})
        target = w[0].parent / 'outside'
        target.mkdir()
        (target / 'x.txt').write_bytes(b'x')
        link = w[0] / 'sharp' / 'link'
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as error:
            if os.name != 'nt' or getattr(error, 'winerror', None) != 1314:
                raise
            # Creating a junction does not require Windows symlink privileges.
            subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(target)],
                           check=True, capture_output=True)
            self.assertTrue(link.is_junction())
        self.bad(w)

    def test_unrelated_root_sibling_ignored(self):
        w = self.world({WIN})
        sib = w[0] / 'unrelated-tool'
        (sib / 'lib').mkdir(parents=True)
        (sib / 'README.md').write_bytes(b'not in the lock\n')
        (sib / 'lib' / 'data.txt').write_bytes(b'inert\n')
        self.ok(w)


if __name__ == '__main__':
    unittest.main()
