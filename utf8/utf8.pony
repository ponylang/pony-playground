"""
Check UTF-8 byte strings and replace malformed sequences.
"""

primitive UTF8
  """
  Decode a byte string under the Unicode maximal subpart rule.
  """
  fun valid(bytes: String): Bool =>
    """
    Return true if the entire string is well-formed UTF-8.
    """
    _first_error(bytes, 0) == bytes.size()

  fun lossy(bytes: String): String =>
    """
    Replace each maximal ill-formed subsequence with one U+FFFD.
    Return the original string when no replacement is necessary.
    """
    var i = _first_error(bytes, 0)
    if i == bytes.size() then return bytes end
    let result = recover iso String(bytes.size()) end
    var start: USize = 0
    while i < bytes.size() do
      result.append(bytes, start, i - start)
      result.push_utf32(0xfffd)
      start = i + _prefix(bytes, i)
      i = _first_error(bytes, start)
    end
    result.append(bytes, start)
    consume result

  fun _first_error(bytes: String, start: USize): USize =>
    var i = start
    try
      while i < bytes.size() do
        (let cp, let count) = bytes.utf32(i.isize())?
        if (count == 1) and (cp == 0xfffd) then break end
        i = i + count.usize()
      end
    end
    i

  fun _prefix(bytes: String, i: USize): USize =>
    // Only a valid prefix of a longer encoding shares a replacement.
    try
      let lead = bytes(i)?
      if (lead < 0xe0) or (lead > 0xf4) then return 1 end
      let second = bytes(i + 1)?
      if (second < 0x80) or (second > 0xbf) or
        ((lead == 0xe0) and (second < 0xa0)) or
        ((lead == 0xed) and (second > 0x9f)) or
        ((lead == 0xf0) and (second < 0x90)) or
        ((lead == 0xf4) and (second > 0x8f))
      then
        return 1
      end
      if (lead >= 0xf0) and ((i + 2) < bytes.size()) then
        if (bytes(i + 2)? and 0xc0) == 0x80 then return 3 end
      end
      2
    else
      1
    end
