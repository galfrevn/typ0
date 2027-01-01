" tools/sdk/terminal.vim
" Manual source-only terminal integration for Vim 9.1 with +terminal +job +channel.
" g:agent_terminal_path must be a canonical absolute standalone executable outside cwd (Vim cannot check hardlinks).
" Optional g:agent_terminal_grant dict {version:1, expires_at:future Unix int, cwd:canonical, executable:configured}, otherwise the legacy manual path applies.
" No arguments, shell, project detection, autocmds, or auto cleanup.
" If cwd is a filesystem root, no executable lies outside it.
" Terminal buffers ignore modelines.
" Manual closure is exit the program then :close or :bdelete! the buffer.

if !exists('s:busy')
  let s:busy = 0
  let s:stop_requested = 0
  let s:job = v:null
  let s:exe = ''
  let s:cwd = ''
endif

function! s:Supported() abort
  return v:version >= 901 && has('terminal') && has('job')
        \ && has('channel') && exists('*term_start')
endfunction

function! s:Fail(message) abort
  echoerr 'AgentTerminal: ' . a:message
endfunction

function! s:IsAbsolute(path) abort
  if has('win32')
    return a:path =~# '^/' || a:path =~# '^[A-Za-z]:[\\/]' || a:path =~# '^\\\\'
  endif
  return a:path =~# '^/'
endfunction

function! s:IsUnder(path, root) abort
  let l:ci = has('win32') || has('mac') || has('macunix')
        \ || (exists('+fileignorecase') && &fileignorecase)
  let l:sep = has('win32') ? '[\\/]' : '/'
  let l:p = split(a:path, l:sep)
  let l:r = split(a:root, l:sep)
  for l:i in range(min([len(l:p), len(l:r)]))
    let l:a = l:p[l:i]
    let l:b = l:r[l:i]
    if l:a ==# l:b | continue | endif
    if l:a =~# '^[ -~]*$' && l:b =~# '^[ -~]*$'
      if l:ci && tolower(l:a) ==# tolower(l:b) | continue | endif
      return 0
    endif
  endfor
  return len(l:p) >= len(l:r)
endfunction

function! s:AdmitGrant(exe, cwd_canon) abort
  if !exists('g:agent_terminal_grant')
    return v:null
  endif
  let l:g = g:agent_terminal_grant
  if type(l:g) != v:t_dict
    call s:Fail('g:agent_terminal_grant must be a dict')
    return {}
  endif
  if len(l:g) != 4 || !has_key(l:g, 'version') || !has_key(l:g, 'expires_at')
        \ || !has_key(l:g, 'cwd') || !has_key(l:g, 'executable')
    call s:Fail('g:agent_terminal_grant must have exactly keys version, expires_at, cwd, executable')
    return {}
  endif
  if type(l:g.version) != v:t_number
    call s:Fail('g:agent_terminal_grant.version must be an integer')
    return {}
  endif
  if l:g.version != 1
    call s:Fail('unsupported_version')
    return {}
  endif
  if type(l:g.expires_at) != v:t_number || l:g.expires_at <= localtime()
    call s:Fail('g:agent_terminal_grant.expires_at must be a future integer Unix time')
    return {}
  endif
  if type(l:g.cwd) != v:t_string || l:g.cwd !=# a:cwd_canon
    call s:Fail('g:agent_terminal_grant.cwd must equal the canonical cwd')
    return {}
  endif
  if type(l:g.executable) != v:t_string || l:g.executable !=# a:exe
    call s:Fail('g:agent_terminal_grant.executable must equal the configured executable')
    return {}
  endif
  return deepcopy(l:g)
endfunction

function! s:Admit() abort
  if !s:Supported()
    call s:Fail('unsupported: requires Vim 9.1 with +terminal +job +channel')
    return {}
  endif
  if !exists('g:agent_terminal_path')
    call s:Fail('g:agent_terminal_path is not set')
    return {}
  endif
  let l:raw = g:agent_terminal_path
  if type(l:raw) != v:t_string || empty(l:raw)
    call s:Fail('g:agent_terminal_path must be a non-empty string')
    return {}
  endif
  if !s:IsAbsolute(l:raw)
    call s:Fail('g:agent_terminal_path must be absolute')
    return {}
  endif
  let l:exe = resolve(simplify(fnamemodify(l:raw, ':p')))
  if l:raw !=# l:exe
    call s:Fail('g:agent_terminal_path must be canonical')
    return {}
  endif
  if !executable(l:exe) || getftype(l:exe) !=# 'file'
    call s:Fail('g:agent_terminal_path must name an executable regular file')
    return {}
  endif
  let l:cwd = getcwd()
  let l:cwd_canon = resolve(simplify(fnamemodify(l:cwd, ':p')))
  if s:IsUnder(l:exe, l:cwd_canon)
    call s:Fail('g:agent_terminal_path must be outside the current working directory')
    return {}
  endif
  let l:grant = s:AdmitGrant(l:exe, l:cwd_canon)
  if type(l:grant) == v:t_dict && empty(l:grant)
    return {}
  endif
  return {'exe': l:exe, 'cwd': l:cwd, 'cwd_canon': l:cwd_canon, 'grant': l:grant}
endfunction

function! s:LiveJob() abort
  if type(s:job) == v:t_job && job_status(s:job) ==# 'run'
    return s:job
  endif
  return v:null
endfunction

function! s:StopOwn() abort
  let l:job = s:LiveJob()
  if type(l:job) == v:t_job
    call job_stop(l:job, 'term')
  endif
endfunction

function! s:NewTermName() abort
  let l:r = reltime()
  return 'AgentTerminal_' . getpid() . '_' . l:r[0] . '_' . l:r[1]
endfunction

function! s:ClaimLeak(term_name, exe, cwd_canon) abort
  if !bufexists(a:term_name)
    return
  endif
  let l:b = bufnr(a:term_name)
  if l:b < 1 || bufname(l:b) !=# a:term_name
    return
  endif
  let l:job = term_getjob(l:b)
  if type(l:job) != v:t_job
    return
  endif
  let l:cmd = []
  try
    let l:cmd = get(job_info(l:job), 'cmd', [])
  catch
  endtry
  if type(l:cmd) != v:t_list || len(l:cmd) != 1 || l:cmd[0] !=# a:exe
    return
  endif
  call setbufvar(l:b, '&modeline', 0)
  let s:job = l:job
  let s:cwd = a:cwd_canon
  let s:exe = a:exe
  call job_stop(l:job, 'term')
endfunction

function! s:Start() abort
  if s:busy
    return
  endif
  let s:busy = 1
  let s:stop_requested = 0
  try
    let l:admit = s:Admit()
    if empty(l:admit)
      return
    endif
    let l:live = s:LiveJob()
    if type(l:live) == v:t_job
      if l:admit.exe ==# s:exe && l:admit.cwd_canon ==# s:cwd
        return
      endif
      call s:Fail('another AgentTerminal is running for a different cwd or executable')
      return
    endif
    let s:job = v:null
    let s:exe = ''
    let s:cwd = ''
    let l:term_name = s:NewTermName()
    if bufexists(l:term_name)
      call s:Fail('terminal buffer name collision')
      return
    endif
    try
      let l:buf = term_start([l:admit.exe], {'cwd': l:admit.cwd, 'curwin': v:false, 'term_name': l:term_name})
    catch
      call s:ClaimLeak(l:term_name, l:admit.exe, l:admit.cwd_canon)
      call s:Fail('term_start failed: ' . v:exception)
      return
    endtry
    if l:buf == 0
      call s:ClaimLeak(l:term_name, l:admit.exe, l:admit.cwd_canon)
      call s:Fail('term_start failed')
      return
    endif
    let l:job = term_getjob(l:buf)
    if type(l:job) != v:t_job
      call s:Fail('terminal job handle unavailable')
      return
    endif
    let s:job = l:job
    let s:cwd = l:admit.cwd_canon
    let s:exe = l:admit.exe
    " Re-admit under try/finally so failures stop the owned job and s:job remains until termination.
    let l:keep = 0
    try
      call setbufvar(l:buf, '&modeline', 0)
      if s:stop_requested
        return
      endif
      let l:after = s:Admit()
      if !empty(l:after) && l:after ==# l:admit && !s:stop_requested
        let l:keep = 1
      endif
    finally
      if !l:keep
        call s:StopOwn()
      endif
    endtry
    if !l:keep
      call s:Fail('admission changed during launch')
    endif
  finally
    let s:busy = 0
    let s:stop_requested = 0
  endtry
endfunction

function! s:Stop() abort
  if s:busy
    let s:stop_requested = 1
    return
  endif
  let s:busy = 1
  try
    call s:StopOwn()
  finally
    let s:busy = 0
  endtry
endfunction

function! s:Revoke() abort
  unlet! g:agent_terminal_path
  call s:Stop()
endfunction

command! -nargs=0 AgentTerminal call s:Start()
command! -nargs=0 AgentTerminalStop call s:Stop()
command! -nargs=0 AgentTerminalRevoke call s:Revoke()
