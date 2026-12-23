vim.opt.number = true
vim.opt.relativenumber = true

-- vim.opt.timeoutlen = 300
-- vim.opt.ttimeoutlen = 30

-- Enable modifying the terminal/window title
vim.opt.title = true

-- Set the title format
vim.opt.titlestring = "%f - nvim"

vim.opt.cursorline = true
-- vim.opt.colorcolumn = { 80 }

vim.opt.backupcopy = "yes" -- It fixed the bun error on --watch --hot

vim.opt.tabstop = 2
vim.opt.shiftwidth = 2
vim.opt.expandtab = true
vim.opt.autoindent = true
vim.opt.smartindent = true

vim.opt.mouse = ""
vim.opt.clipboard = "unnamedplus"

-- Clipboard
if os.getenv("SSH_TTY") or os.getenv("SSH_CONNECTION") then
  local osc52 = require("vim.ui.clipboard.osc52")
  vim.g.clipboard = {
    name = "OSC 52",
    copy = {
      ["+"] = osc52.copy("+"),
      ["*"] = osc52.copy("*"),
    },
    paste = {
      ["+"] = function()
        return vim.split(vim.fn.getreg('"'), "\n")
      end,
      ["*"] = function()
        return vim.split(vim.fn.getreg('"'), "\n")
      end,
    },
  }
end

vim.opt.wrap = false
vim.opt.hlsearch = true
vim.opt.incsearch = true

-- Tenta manter o cursor mais ao centro no scroll
vim.opt.scrolloff = math.floor(vim.o.lines * 0.145)
vim.opt.sidescrolloff = math.floor(vim.o.columns * 0.08)

vim.opt.sessionoptions =
  "blank,buffers,curdir,folds,help,tabpages,winsize,winpos,terminal,localoptions"

-- Render tabs and white spaces
vim.opt.list = true
-- vim.opt.listchars = "tab:>-,trail:-,lead:·,eol:¬"

-- restaura posição do cursor
vim.cmd([[
  autocmd BufReadPost * if line("'\"") > 0 && line("'\"") <= line("$") |
    \ exe "normal! g`\"" | endif
]])

-- highlight on yank
vim.api.nvim_create_autocmd("TextYankPost", {
  callback = function()
    -- hl_op replaced on_yank in Neovim 0.13
    local highlight = vim.hl.hl_op or vim.hl.on_yank
    highlight({ higroup = "IncSearch", timeout = 1000 })
  end,
})
