# extract an archive (rar etc.) with system libarchive via ctypes; sanitises paths; never executes content
import ctypes, sys, os
L = ctypes.CDLL('libarchive.so.13')
L.archive_read_new.restype = ctypes.c_void_p
L.archive_entry_pathname.restype = ctypes.c_char_p; L.archive_entry_pathname.argtypes=[ctypes.c_void_p]
L.archive_entry_pathname_utf8.restype = ctypes.c_char_p; L.archive_entry_pathname_utf8.argtypes=[ctypes.c_void_p]
L.archive_entry_filetype.restype = ctypes.c_uint; L.archive_entry_filetype.argtypes=[ctypes.c_void_p]
for fn in ['archive_read_support_format_all','archive_read_support_filter_all','archive_read_free']: getattr(L,fn).argtypes=[ctypes.c_void_p]
L.archive_read_open_filename.argtypes=[ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
L.archive_read_next_header.argtypes=[ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
L.archive_read_data.argtypes=[ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]; L.archive_read_data.restype=ctypes.c_ssize_t
L.archive_error_string.restype=ctypes.c_char_p; L.archive_error_string.argtypes=[ctypes.c_void_p]
src, out = sys.argv[1], sys.argv[2]
a = L.archive_read_new(); L.archive_read_support_format_all(a); L.archive_read_support_filter_all(a)
if L.archive_read_open_filename(a, src.encode(), 1<<16) != 0: sys.exit('open fail '+str(L.archive_error_string(a)))
e = ctypes.c_void_p(); n=0; buf = ctypes.create_string_buffer(1<<20)
outr = os.path.realpath(out)
while True:
    r = L.archive_read_next_header(a, ctypes.byref(e))
    if r == 1: break
    if r < -20: sys.exit('hdr err '+str(L.archive_error_string(a)))
    p = L.archive_entry_pathname_utf8(e) or L.archive_entry_pathname(e)
    p = p.decode('utf8','replace').replace('\\','/').lstrip('/')
    dest = os.path.realpath(os.path.join(out, p))
    if not dest.startswith(outr+os.sep): print('skip unsafe', p); continue
    if L.archive_entry_filetype(e) != 0o100000: continue  # regular files only
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest,'wb') as f:
        while True:
            k = L.archive_read_data(a, buf, len(buf))
            if k < 0: print('data err', p, L.archive_error_string(a)); break
            if k == 0: break
            f.write(buf.raw[:k])
    n+=1
L.archive_read_free(a); print('extracted', n, 'from', src)
