"""A spool's reorder link comes from the filament register's Link column, matched on its Spool and Colour words.
python tools/test_register_links.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

reg = os.path.join(tempfile.mkdtemp(), "filament.md")
open(reg, "w", encoding="utf-8").write("""# Filament
| Spool | Material | Colour | Price per kg | Link |
| --- | --- | --- | --- | --- |
| SnapSpeed PLA (RFID) | PLA | Blue | £20 | https://shop.example/blue |
| SnapSpeed PLA (RFID) | PLA | Black | £20 | https://shop.example/black |
| SUNLU PETG | PETG | Black | £7.86 | |
| SUNLU PETG | PETG | White | £7.86 | javascript:alert(1) |
""")
assert workshop.filament_link(reg, "Snapmaker PLA SnapSpeed black") == "https://shop.example/black"
assert workshop.filament_link(reg, "SUNLU PETG Black") is None          # no link pasted yet
assert workshop.filament_link(reg, "SUNLU PETG White") is None          # only https links
assert workshop.filament_link(reg, "Elegoo PLA black") is None
assert workshop.filament_link(None, "x") is None and workshop.filament_link(reg, "") is None
assert workshop.filament_prices(reg) == {"PLA": 20.0, "PETG": 7.86}   # the new column leaves prices alone
print("ok")
