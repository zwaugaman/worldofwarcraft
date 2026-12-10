function ConvertTo-WindowsArgumentList {
    param([AllowEmptyCollection()][string[]] $Arguments)

    # Start-Process joins ArgumentList into one Windows command line. Escape for
    # the native parser, including backslashes before quotes and at the end.
    $quoted = foreach ($argument in $Arguments) {
        $escaped = [regex]::Replace($argument, '(\\*)"', '$1$1\"')
        $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
        '"' + $escaped + '"'
    }
    $quoted -join ' '
}
