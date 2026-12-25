Test wheel of the 0.5 branch for installing on the Creality Hi. Not a release.

On the printer, as root:

    python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/hi-test/test.py').read())"
