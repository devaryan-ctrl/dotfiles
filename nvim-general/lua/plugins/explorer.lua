return {
  {
    "stevearc/oil.nvim",
    lazy = false, -- default_file_explorer must be set before the first :edit
    dependencies = { "nvim-mini/mini.icons" },
    ---@module "oil"
    ---@type oil.SetupOpts
    opts = {
      default_file_explorer = true,
      columns = { "icon" },
      lsp_file_methods = { enabled = true, timeout_ms = 1000 },
      constrain_cursor = "editable",
      float = { win_options = { winblend = 20 } },
      keymaps = {
        ["q"] = "actions.close",
      },
      view_options = {
        show_hidden = true,
        is_always_hidden = function(name)
          return name == ".git"
            or name == "build"
            or name == "out"
            or name == "dist"
            or name == "__pycache__"
            or name == ".venv"
            or name == ".mypy_cache"
            or name == ".pytest_cache"
            or name == ".ruff_cache"
            or name:match("%.egg%-info$") ~= nil
        end,
      },
    },
  },
}
