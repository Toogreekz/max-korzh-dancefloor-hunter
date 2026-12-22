#!/bin/sh
rm -f /app/data/chrome-profile/SingletonLock /app/data/chrome-profile/SingletonSocket /app/data/chrome-profile/SingletonCookie
exec xvfb-run -a --server-args="-screen 0 1366x900x24" python -m app.main "$@"
