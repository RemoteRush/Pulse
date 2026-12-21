"""Fetch or verify the unmodified PawnIO setup package and matching source."""
import hashlib
from pathlib import Path
import urllib.request
from zipfile import ZipFile

from sensor_setup import DRIVER_HASH, DRIVER_FILE

SOURCES = {
    DRIVER_FILE: (
        'https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe',
        DRIVER_HASH),
    'Drivers/PawnIO-2.2.0-source.zip': (
        'https://codeload.github.com/namazso/PawnIO/zip/refs/tags/2.2.0',
        '93aa5d410b76c71e9004cac406ed19d0550a735410a9abe4d0c9a838b8b98eac'),
    'Drivers/PawnPP-source.zip': (
        'https://codeload.github.com/namazso/PawnPP/zip/e64e4c37b2d8ba0d8ee57205faf8183aee12c438',
        '20aa0638b95c90d296935310f3f28cc22de1fb24855c5baa6721e2ae95eb6042'),
}


def verify(root=Path('dist'), download=False):
    for name,(url,digest) in SOURCES.items():
        file = root/name
        if not file.exists() and download:
            with urllib.request.urlopen(url,timeout=60) as response:
                data = response.read(32*1024**2)
            if hashlib.sha256(data).hexdigest()!=digest:
                raise ValueError('Unexpected upstream package '+name)
            file.parent.mkdir(exist_ok=True,parents=True)
            file.write_bytes(data)
        if hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
            raise ValueError('Invalid driver package '+name)
    license_name = 'Drivers/COPYING.txt'
    with ZipFile(root/'Drivers/PawnIO-2.2.0-source.zip') as source:
        license_data = source.read('PawnIO-2.2.0/COPYING')
    if download:
        (root/license_name).write_bytes(license_data)
    if (root/license_name).read_bytes()!=license_data:
        raise ValueError('Incorrect PawnIO license')
    return [*SOURCES,license_name]


if __name__=='__main__':
    verify(download=True)
    print('Verified the pinned PawnIO release and source packages.')
