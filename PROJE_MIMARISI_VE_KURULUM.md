# Akıllı Depo / Koli Yönetim Sistemi — Mimari ve Kurulum Kılavuzu

Bu doküman, `2_Backend_FastAPI` projesinin **gerçek dosya yapısını**, ölçüm algoritmasını, veritabanı şemasını, tüm REST API uç noktalarını ve kurulum adımlarını birebir yansıtır.

## 1. Sistem Özeti ve Dizin Mimarisi

| Katman | Teknoloji Yığını | Dosya / Dizin | Sorumluluk |
| :--- | :--- | :--- | :--- |
| **Backend API & Görüntü İşleme** | Python 3.10–3.12, FastAPI, OpenCV 4.8–5.x, NumPy, SQLAlchemy 2.0, Pydantic | `app/` (`core/`, `db/`, `schemas/`, `services/`, `routers/`, `main.py`) + geriye dönük uyumlu `backend_service.py` | `DICT_5X5_50` 50×50 mm ArUco homografi rektifikasyonlu çift açılı ölçüm, EAN-13 (200–299 dahili önek) & Koli QR çözümleme/etiketleme, 3D Bin Packing, atomik koli yönetimi |
| **Veritabanı & Migration** | MSSQL (T-SQL) / SQLite, Alembic | `alembic/` (`0001_initial_schema.py`), `database_schema.sql`, `tools/seed_db.py`, `tools/check_db.py` | `Products`, `BoxTypes`, `Boxes`, `BoxItems`, `BoxPlacements`, `AuditLogs` tabloları; MSSQL görünümleri ve saklı yordamları; tutarlılık kontrol betiği |
| **Kalibrasyon & Etiket Çıktıları** | python-docx, ReportLab, Pillow | `tools/generate_labels.py`, `aruco.docx`, `aruco_marker_50mm.pdf`, `aruco_marker_5x5cm.png` | Siyah dış kenarı tam `50.0 ± 0.2 mm` (300 DPI, 10 mm quiet-zone dışarıda) basılabilir referans kartı ve 100 mm ölçek cetveli |
| **Mobil / Masaüstü İstemci** | C# 12, .NET 8 LTS MAUI (`SmartWarehouse.Client`) | `SmartWarehouseApp/` (`Models/`, `Services/`, `ViewModels/`, `Views/`, `Converters/`, `Resources/Strings/`) | Uygulama içi Sunucu Ayarları (`Preferences` + `/health`), `CommunityToolkit.Maui.Camera` canlı ArUco kılavuzu, `ZXing.Net.Maui` cihaz içi barkod/QR tarayıcı, `IHttpClientFactory` + Polly |
| **Test & CI** | pytest / unittest, httpx, GitHub Actions | `tests/`, `test_backend_verification.py`, `.github/workflows/ci.yml` | P0/P1/P2 birim, regresyon (12 MP) ve API testleri; Python 3.10–3.12 × OpenCV 4/5 CI matrisi |

## 2. Çift Açılı Görüntü İşleme, Homografi ve Koplanarite Kuralı

1. **Referans Nesne Standardı:** `DICT_5X5_50` (varsayılan `marker_id=0`), siyah dış kenar `50.0 × 50.0 mm` (`ARUCO_MARKER_SIZE_MM` ortam değişkeni ile konfigüre edilebilir). Beyaz quiet-zone (10 mm) siyah kare boyutuna dahil değildir.
2. **Homografi Rektifikasyonu:** Tespit edilen 4 marker köşesinden `cv2.getPerspectiveTransform` / `cv2.warpPerspective` ile görüntü marker düzlemine rektifiye edilir; 0–20° perspektif eğimi ve ±15° düzlem içi döndürme hatası düzeltilir.
3. **Koplanarite Kuralı (Zorunlu):**
   - **Üst (Kuşbakışı) Çekim:** ArUco kartı ürünün **üst yüzeyiyle aynı yükseklik düzlemine** yerleştirilmelidir (zeminde bırakılırsa kamera mesafesine bağlı paralaks büyüme hatası oluşur).
   - **Yan (Profil) Çekim:** ArUco kartı ürünün ön yüzüyle aynı derinlik düzleminde ve zemin hizasında dik konumlandırılmalıdır.
4. **Güvenilirlik ve Reddetme Kuralları:**
   - Marker bulunamazsa sessiz yedek akış çalıştırılmaz; `HTTP 422` ve açıklayıcı Türkçe hata dönülür.
   - Ölçülen boyutlar `< 1.0 cm` veya `> 300.0 cm` ise `HTTP 422` ile reddedilir.
   - Üst görüntü boyutları ile yan görüntü yatay uzunluğu çapraz doğrulanır (`> %3` farkta `warnings` eklenir ve `confidence` düşürülür).
   - Büyük telefon fotoğrafları (12–50 MP) işlem öncesi uzun kenarı `2000 px` olacak şekilde ölçeklenir ve tüm alan eşikleri görüntü alanına göreli hesaplanır.

## 3. 3D Bin Packing ve Koli İş Kuralları

- **Algoritma:** `BinPacking3DEngine`, 6 ortogonal yönelim ve 3 ayrık artık boşluk bölgesi kullanan deterministik **guillotine / artık boşluk tabanlı 3D sezgisel** algoritmadır.
- **Pratik Doluluk ve Ağırlık Politikası:** Koliye ürün eklerken mevcut + yeni kalemler birlikte 3D katmanlı yerleşim (`BoxPlacements`) ve pratik hacim sınırı (`PRACTICAL_FILL_FACTOR`, varsayılan `%90`) ile doğrulanır. Ağırlık kapasitesi sunucu politikasıyla (`ENFORCE_WEIGHT_CONSTRAINT=true`) zorunlu tutulur.
- **Eşzamanlılık ve Tutarlılık:** Koli güncellemeleri `Decimal` hassasiyetle ve satır kilidi (`WITH (UPDLOCK, ROWLOCK)` / `FOR UPDATE` / SQLite yazma kilidi) + `Version` sayacıyla yapılır. Doluluk her zaman `BoxItems` üzerinden canlı hesaplanır.

## 4. REST API Uç Noktaları

| HTTP Metodu ve Yol | Açıklama |
| :--- | :--- |
| `GET /health` | Servis durumu, kalibrasyon modu, `marker_size_mm` ve veritabanı bağlantı durumu. |
| `GET /metrics` | Prometheus uyumlu HTTP ve ölçüm kalibrasyon metrikleri. |
| `POST /api/v1/vision/measure-dual-angle` | `top_image` + `side_image` alır; boyutlar, hacim, barkod, `marker_detected`, `marker_id`, `ppm_top`, `ppm_side`, `confidence`, `warnings` döner. |
| `POST /api/v1/vision/scan-code` | Görselden EAN-13 veya Koli QR çözümler; hangi çözücünün (`decoder_used`) bulduğunu döner. |
| `GET /api/v1/vision/aruco-marker` | `physical_mm`, `quiet_zone_mm`, `dpi`, `format=png\|pdf` parametreleriyle baskıya hazır ArUco döner. |
| `GET /api/v1/labels/box/{box_qr}.png` / `.pdf` | Basılabilir Koli QR etiketi (PNG veya PDF). |
| `GET /api/v1/labels/product/{ean13}.png` / `.pdf` | Basılabilir EAN-13 ürün barkod etiketi (PNG veya PDF). |
| `GET /api/v1/products` | Ürünleri listeler (`only_active`, `limit`, `offset`). |
| `POST /api/v1/products` | Yeni ürün ekler (boş EAN-13 için `200` önekli dahili kod üretir) ve 3D Bin Packing önerilerini döner. |
| `GET /api/v1/products/{ean13}` | Ürünün boyutlarını ve bulunduğu kolileri döner. |
| `PATCH /api/v1/products/{ean13}` (`PUT`) | Ürün bilgilerini günceller veya pasife alır. |
| `GET /api/v1/box-types` | Koli tiplerini listeler (`only_active`, `limit`, `offset`). |
| `POST /api/v1/box-types` | Yeni koli tipi tanımlar. |
| `PATCH /api/v1/box-types/{box_type_id}` (`PUT`) | Koli tipini günceller veya pasife alır. |
| `GET /api/v1/boxes` | Fiziksel kolileri canlı doluluk oranlarıyla listeler (`only_open`, `limit`, `offset`). |
| `POST /api/v1/boxes/start` | `BOX-YYYYMMDD-XXXXX` tekil QR ile yeni açık koli başlatır. |
| `GET /api/v1/boxes/{box_qr}` | Koli içeriği, canlı doluluk ve 3D yerleşim (`placements`) detaylarını döner. |
| `POST /api/v1/boxes/{box_qr}/items` | Koliye ürün ekler (3D fit, `%90` pratik hacim, ağırlık limiti, satır kilidi). |
| `DELETE /api/v1/boxes/{box_qr}/items` | Koliden ürün eksiltir/siler (gövde veya sorgu parametresi; yalnızca açık kolide). |
| `POST /api/v1/boxes/{box_qr}/items/remove` | Proxy-uyumlu ürün eksiltme/silme alternatifi. |
| `POST /api/v1/boxes/{box_qr}/seal` | Açık koliyi mühürler (`Status: 0 -> 1`). |
| `POST /api/v1/boxes/{box_qr}/ship` | Mühürlü koliyi sevk edildi durumuna geçirir (`Status: 1 -> 2`). |

## 5. Kurulum ve Çalıştırma

### 5.1. Backend (Python 3.10–3.12)

```bash
pip install -r requirements.txt
# Veritabanı migration (SQLite varsayılan veya MSSQL_CONNECTION_STRING ile MSSQL)
alembic upgrade head
# Başlangıç verisi (isteğe bağlı; startup da otomatik kontrol eder)
python -m tools.seed_db
# Servisi başlat
uvicorn backend_service:app --host 0.0.0.0 --port 8000
```

İsteğe bağlı ortam değişkenleri:
- `MSSQL_CONNECTION_STRING`: MSSQL bağlantı dizesi (boşsa yerel SQLite kullanılır).
- `ARUCO_MARKER_SIZE_MM`: Fiziksel siyah marker boyutu (varsayılan `50.0`).
- `SMARTWAREHOUSE_API_KEY`: Tanımlanırsa korumalı uçlarda `X-API-Key` başlığı zorunlu olur.
- `CORS_ALLOWED_ORIGINS`: Virgülle ayrılmış izinli origin listesi.

### 5.2. MSSQL Kurulumu ve SQLite -> MSSQL Veri Taşıma

1. Proje kökündeki `.env.example` dosyasını `.env` olarak kopyalayıp kendi MSSQL sunucu bilgilerinizi girin (`MSSQL_SERVER`, `MSSQL_DATABASE`, `MSSQL_TRUSTED_CONNECTION` veya `MSSQL_USERNAME` + `MSSQL_PASSWORD` ya da doğrudan `MSSQL_CONNECTION_STRING`).
2. MSSQL'de boş bir veritabanı oluşturun (ör. `SmartWarehouseDB`, önerilen collation: `Turkish_CI_AS`).
3. **Sıfırdan kurulum (Alembic):**
   ```bash
   alembic upgrade head
   python -m tools.seed_db
   ```
4. **Mevcut `smart_warehouse_local.db` verilerini MSSQL'e taşıma (T-SQL View/SP/Index dahil):**
   ```bash
   # Önce bağlantıyı ve aktarılacak satırları test et (yazma yapmaz)
   python -m tools.migrate_sqlite_to_mssql --dry-run

   # Şemayı (database_schema.sql) uygulayıp tüm kayıtları kimlik (IDENTITY) değerleriyle taşı
   python -m tools.migrate_sqlite_to_mssql --apply-schema-sql
   ```
5. Servisi başlatın ve `GET /health` yanıtında `"database_connected": true` ile `"database_dialect": "mssql"` olduğunu doğrulayın.

### 5.3. Testler ve Veritabanı Denetimi

```bash
pytest -q
# Aktif veritabanını (.env / MSSQL veya SQLite) denetle:
python -m tools.check_db
# Veya belirli bir SQLite dosyasını denetle:
python -m tools.check_db --db smart_warehouse_local.db
python -m tools.generate_labels
```

### 5.4. .NET 8 MAUI İstemci (`SmartWarehouseApp/`)

- .NET 8 SDK ve MAUI workload (`dotnet workload install maui`) gerektirir.
- Visual Studio 2022 (17.8+) veya `dotnet build SmartWarehouseApp/SmartWarehouseApp.csproj -f net8.0-android` ile derleyin.
- Fiziksel Android/iOS cihazlarda uygulama içi **Ayarlar** sekmesinden backend bilgisayarınızın LAN IP adresini (ör. `http://192.168.1.50:8000`, Release'de `https://...`) girip **Bağlantıyı Test Et** butonuna basın. Android geliştirme için kendi LAN IP'nizi `Platforms/Android/Resources/xml/network_security_config.xml` içine ekleyin.
