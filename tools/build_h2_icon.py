"""Build a multi-resolution Windows icon from the application's vector mark."""
from pathlib import Path
import struct
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


def build():
    folder = Path(__file__).resolve().parents[1] / "assets" / "hydrogen"
    renderer = QSvgRenderer(str(folder / "h2.svg"))
    assert renderer.isValid()
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    data = bytearray()
    for size in sizes:
        image = QImage(size, size, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        if not image.save(buf, "PNG"):
            raise RuntimeError("PNG encoding failed")
        png = bytes(buf.data())
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                              len(png), 6 + 16 * len(sizes) + len(data))
        data.extend(png)
    (folder / "hydrogen.ico").write_bytes(header + data)


if __name__ == "__main__":
    build()
