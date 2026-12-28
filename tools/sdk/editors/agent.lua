vim.api.nvim_create_user_command("Agent", function()
  local bin = vim.env.AGENT_BIN
  if not bin or bin:sub(1, 1) ~= "/" or vim.fn.executable(bin) ~= 1 then
    error("Set AGENT_BIN to the absolute path of the native executable")
  end
  vim.cmd("botright new")
  if vim.fn.jobstart({ bin }, { term = true }) <= 0 then
    error("Failed to start agent")
  end
  vim.cmd("startinsert")
end, {})
