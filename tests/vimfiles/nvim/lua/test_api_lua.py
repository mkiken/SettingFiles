import shutil
import subprocess
import unittest
from pathlib import Path

from support import sanitized_env

ROOT = Path(__file__).resolve().parents[4]


class ApiTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("nvim"), "nvim is required")
    def test_yank_and_delete_do_not_warn(self):
        script = '''
local original = vim.hl.hl_op
local calls = 0
vim.hl.hl_op = function(opts)
  assert(opts.higroup == "Visual" and opts.timeout == 300)
  calls = calls + 1
  return original(opts)
end
dofile("vimfiles/nvim/lua/api.lua")
vim.api.nvim_buf_set_lines(0, 0, -1, false, {"one", "two"})
vim.cmd("normal! dd")
vim.cmd("normal! yy")
assert(calls == 2)
assert(not vim.api.nvim_exec2("messages", {output = true}).output:find("deprecated"))
'''
        result = subprocess.run(
            ["nvim", "--headless", "-u", "NONE", "--cmd", "set noswapfile", "+lua " + script, "+qa!"],
            cwd=ROOT, env=sanitized_env(), capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Error detected", result.stderr)
