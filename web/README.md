# Recorded demo (static)

Replays one recorded Guided-demo run in the browser. No server, no hardware, no ns-3 data.
It is a recording for illustration, not a live system.

Rebuild:
    cd ~/dqn && source ~/dqn-env/bin/activate
    python3 dashboard/tools/record_demo.py      # needs torch + dqn.pt, writes web/recorded.json
    python3 dashboard/tools/build_static.py     # rebuilds web/ from dashboard/static
Preview locally:  cd web && python3 -m http.server 8000
