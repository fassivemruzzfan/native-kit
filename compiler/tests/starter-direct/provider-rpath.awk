# Read exactly one absolute LC_RPATH from otool -l without splitting a pathname
# on spaces/tabs. Remove only the terminal offset field added by otool.
$1 == "cmd" {
    active = ($2 == "LC_RPATH")
    if (active) commands++
    next
}
active && $1 == "path" {
    paths++
    value = $0
    if (!sub(/^[[:space:]]*path[[:space:]]+/, "", value) ||
        !sub(/ \(offset [0-9]+\)$/, "", value) || substr(value, 1, 1) != "/") bad = 1
}
END {
    if (bad || commands != 1 || paths != 1) exit 1
    print value
}
