import unittest

import verify_boot


class BootAuditTests(unittest.TestCase):
    def fixture(self):
        functions = ('initSystem', 'gfxInitDefault', 'consoleInit', 'aptMainLoop',
                     '__libc_init_array', 'osSetSpeedupEnable')
        data = ('__system_argc', '__system_argv', '__data_start', '__bss_start__', '__bss_end__',
                '__end__', '__exidx_start', '__exidx_end', '__init_array_start', '__init_array_end',
                '?gHungerStageCount~~3IA', '?gHungerStages~~3PAPAVBGSHungerStage~~A')
        return {**{n: ['T', '100000'] for n in functions}, **{n: ['B', 'cb0000'] for n in data},
                '__fnv_F_0089f4e0': ['T', '102de0']}

    def test_real_runtime_passes(self):
        verify_boot.verify(self.fixture(), {})

    def test_trapped_init_system_fails_even_when_weak(self):
        elf = self.fixture()
        elf['initSystem'][0] = 'W'
        with self.assertRaisesRegex(ValueError, 'initSystem'):
            verify_boot.verify(elf, {'initSystem': ['W', '963ed0']})

    def test_runtime_data_cannot_be_code(self):
        elf = self.fixture()
        elf['__system_argc'][0] = 'W'
        with self.assertRaisesRegex(ValueError, '__system_argc'):
            verify_boot.verify(elf, {})

    def test_weak_player_getter_is_rejected(self):
        elf = self.fixture()
        elf['__fnv_F_0089f4e0'][0] = 'W'
        with self.assertRaisesRegex(ValueError, 'shim did not override'):
            verify_boot.verify(elf, {})

    def test_hunger_global_cannot_be_code(self):
        elf = self.fixture()
        elf['?gHungerStages~~3PAPAVBGSHungerStage~~A'][0] = 'W'
        with self.assertRaisesRegex(ValueError, 'game global'):
            verify_boot.verify(elf, {})


if __name__ == '__main__':
    unittest.main()
