" tools/sdk/terminal.vim
" Manual source-only terminal integration for Vim 9.1 with +terminal +job +channel.
" Limitations:
" - Requires Vim 9.1 and +terminal +job +channel.
" - Requires g:agent_terminal_path: canonical immutable standalone single-link executable outside cwd (Vim can't check hardlinks).
" - No arguments, shell, project detection, autocmds, or automatic cleanup.
" - Project boundary is canonical cwd. If cwd is a filesystem root, no executable is outside it.
" - No modelines are trusted in the terminal buffer.
" - Manual closure: exit the program, then use :close or :bdelete! on the terminal buffer.
" - No user option interpolation in Ex commands and no external dependencies.

function! s:Supported() abort
  return v:version >= 901
        \ && has('terminal')
        \ && has('job')
        \ && has('channel')
        \ && exists('*term_start')
endfunction

function! s:Fail(message) abort
  echoerr 'AgentTerminal: ' . a:message
endfunction

function! s:IsAbsolute(path) abort
  if has('win32')
    return a:path =~# '^/'
          \ || a:path =~# '^[A-Za-z]:[\\/]'
          \ || a:path =~# '^\\\\'
  endif
  return a:path =~# '^/'
endfunction

function! s:IsUnder(path, root) abort
  " Compare components until ASCII proves disjoint. Non-ASCII is uncertain.
  let l:ci = has('win32') || has('mac') || has('macunix') || (exists('+fileignorecase') && &fileignorecase)
  let l:sep = has('win32') ? '[\\/]' : '/'
  let l:p = split(a:path, l:sep)
  let l:r = split(a:root, l:sep)
  let l:n = min([len(l:p), len(l:r)])
  for l:i in range(l:n)
    let l:a = l:p[l:i]
    let l:b = l:r[l:i]
    if l:a ==# l:b
      continue
    endif
    if l:a =~# '^[ -~]*$' && l:b =~# '^[ -~]*$'
      if l:ci && tolower(l:a) ==# tolower(l:b)
        continue
      endif
      return 0
    endif
  endfor
  return len(l:p) >= len(l:r)
endfunction

function! s:Start() abort
  if !s:Supported()
    call s:Fail('unsupported: requires Vim 9.1 with +terminal +job +channel')
    return
  endif

  if !exists('g:agent_terminal_path')
    call s:Fail('g:agent_terminal_path is not set')
    return
  endif

  let l:raw = g:agent_terminal_path
  if type(l:raw) != v:t_string || empty(l:raw)
    call s:Fail('g:agent_terminal_path must be a non-empty string')
    return
  endif

  if !s:IsAbsolute(l:raw)
    call s:Fail('g:agent_terminal_path must be absolute')
    return
  endif

  let l:exe = resolve(simplify(fnamemodify(l:raw, ':p')))
  if l:raw !=# l:exe
    call s:Fail('g:agent_terminal_path must be canonical')
    return
  endif

  if !executable(l:exe) || getftype(l:exe) !=# 'file'
    call s:Fail('g:agent_terminal_path must name an executable regular file')
    return
  endif

  let l:cwd = getcwd()
  let l:cwd_canon = resolve(simplify(fnamemodify(l:cwd, ':p')))
  if s:IsUnder(l:exe, l:cwd_canon)
    call s:Fail('g:agent_terminal_path must be outside the current working directory')
    return
  endif

  try
    let l:buf = term_start([l:exe], {'cwd': l:cwd, 'curwin': v:false})
  catch
    call s:Fail('term_start failed: ' . v:exception)
    return
  endtry

  if l:buf == 0
    call s:Fail('term_start failed')
    return
  endif

  call setbufvar(l:buf, '&modeline', 0)
endfunction

command! -nargs=0 AgentTerminal call s:Start()
