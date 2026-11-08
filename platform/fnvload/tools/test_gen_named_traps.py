import subprocess
import unittest
from unittest.mock import patch

import gen_named_traps as traps


class NamedTrapsTests(unittest.TestCase):
    def test_library_definitions_override_references(self):
        output = '''main.o:
initSystem U
consoleInit U
libctru.a[initSystem.o]:
initSystem W 0 60
libctru.a[console.o]:
consoleInit T 0 180
optional w
'''
        with patch.object(traps.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, output)):
            defined, undefined = traps.symbols('nm', ['main.o', 'libctru.a'])
        self.assertFalse({'initSystem', 'consoleInit'} & (undefined - defined))
        self.assertNotIn('optional', defined)

    def test_partial_nm_output_is_fatal(self):
        error = subprocess.CalledProcessError(1, 'nm', output='initSystem U', stderr='library not found')
        with patch.object(traps.subprocess, 'run', side_effect=error):
            with self.assertRaises(subprocess.CalledProcessError):
                traps.symbols('nm', ['missing-library.a'])

    def test_response_file_uses_native_paths(self):
        def run(args, **kwargs):
            if args[0] == 'cygpath':
                return subprocess.CompletedProcess(args, 0, 'C:/devkitPro/libctru/lib/libctru.a\n')
            with open('.named_traps_nm.rsp') as f:
                self.assertIn('C:/devkitPro/libctru/lib/libctru.a', f.read())
            self.assertTrue(kwargs['check'])
            return subprocess.CompletedProcess(args, 0, 'initSystem W 0 60\n')
        with patch.object(traps.os, 'name', 'nt'), patch.object(traps.subprocess, 'run', side_effect=run):
            defined, _ = traps.symbols('nm', ['/opt/devkitpro/libctru/lib/libctru.a'])
        self.assertIn('initSystem', defined)

    def test_runtime_symbols_are_not_game_traps(self):
        for name in ('__bss_start__', '__bss_end__', '__end__', '__exidx_start', '__exidx_end', '_init', '_fini'):
            self.assertIn(name, traps.RUNTIME)
        self.assertTrue('__real_free'.startswith(traps.RUNTIME_PREFIXES))

    def test_msys_python_also_converts_paths(self):
        with patch.object(traps.os, 'name', 'posix'), patch.object(traps.sys, 'platform', 'cygwin'), \
             patch.object(traps.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'C:/devkitPro/libctru.a\n')):
            self.assertEqual(traps.native_path('/opt/devkitpro/libctru.a'), 'C:/devkitPro/libctru.a')

    def test_hunger_globals_are_data(self):
        self.assertTrue(traps.is_data_symbol('?gHungerStageCount~~3IA'))
        self.assertTrue(traps.is_data_symbol('?gHungerStages~~3PAPAVBGSHungerStage~~A'))
        self.assertFalse(traps.is_data_symbol('?InitItem~BGSHungerStage~~UAAXXZ'))


if __name__ == '__main__':
    unittest.main()
