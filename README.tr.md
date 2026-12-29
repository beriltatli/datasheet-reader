# Datasheet Okuyucu

[English](README.md) · [Türkçe](README.tr.md) · [हिन्दी](README.hi.md)

Elektronik bileşen PDF'lerindeki voltaj, akım ve pin tablolarını bulur, ekranda gösterir, Excel veya CSV olarak kaydeder. Tamamen bilgisayarında çalışır, internete dosya göndermez.

**VS Code'da:** klasörü aç, `F5`'e bas. Tarayıcıda arayüz açılır, dili sağ üstten seçersin.

**Terminalde:**

```bash
.venv/bin/python -m datasheet_okuyucu                            # arayüz
.venv/bin/python -m datasheet_okuyucu dosya.pdf --lang tr        # cikti/ klasörüne Excel
.venv/bin/python -m datasheet_okuyucu pdfler --format csv        # klasördeki tüm PDF'ler
.venv/bin/python -m pytest                                       # testler
```

**Başka bilgisayarda kurulum:** `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`

| Dosya | Görevi |
|---|---|
| `datasheet_okuyucu/extractor.py` | PDF'ten tablo çıkaran motor |
| `datasheet_okuyucu/web.py`, `static/` | Arayüz |
| `datasheet_okuyucu/static/i18n.json` | Çeviriler (yeni dil buraya eklenir) |
| `datasheet_okuyucu/export.py` | Excel ve CSV |
| `ornek/` | Uydurma örnek datasheet'ler |

**Sınırları**

- Parametre adları ve açıklamalar datasheet'te yazdığı dilde kalır; çevrilen kısım arayüz ve sütun başlıklarıdır.
- Taranmış (görüntü) PDF'leri okumaz, önce OCR gerekir. Pin şeması çizimlerinden yalnızca transistör ve diyot sembolleri okunur (uç adı ve numarası metin olarak yazılmışsa); entegrelerin kılıf çizimleri okunmaz.
- Alışılmadık düzendeki tablolar atlanabilir. Program, değer içeriyor gibi görünüp okunamayan sayfaları uyarı olarak listeler, ama her kaybı yakalayamaz.
- Bazı PDF'lerde µ işareti çözülemiyor. Birimin önünde böyle tek bir işaret varsa µ kabul edilir (`(cid:3)Adc` → µA).
- Adı okunamayan satırlar `?` ile gösterilir.
- Değeri devrende kullanmadan önce sayfa numarasına tıklayıp PDF'ten doğrula.
