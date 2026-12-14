# Akıllı Depo ve Koli Yönetim Sistemi (SmartWarehouse v2)

Çift açılı (üst + yan) kamera görüntülerinden **5×5 cm ArUco referans kartı** ve çevrimdışı yapay zeka modelleri (**MobileSAM-ONNX** + **Depth Anything V2 Small**) kullanarak ürün boyut/hacim ölçümü yapan, **3D Bin Packing** ile koli yerleşimi öneren, barkod/QR etiket üreten ve tüm verilerini **Microsoft SQL Server (MSSQL)** üzerinde yöneten depo otomasyon sistemidir.

> **Önemli Mimari Notlar:**
> - **Veritabanı:** Sistem **yalnızca Microsoft SQL Server (MSSQL)** ile çalışır (SQLite veya başka veritabanı desteklenmez).
> - **Yapay Zeka Modelleri:** Lokal **MobileSAM-ONNX** (segmentasyon) ve **Depth Anything V2 Small** (derinlik ayrımı) modelleri zorunludur; ilk çalıştırmada otomatik indirilir.
> - **İstemci:** `.NET 10` LTS MAUI (`SmartWarehouseApp/`).

---

## Temel Özellikler

- **Çift Açılı Boyut & Hacim Ölçümü:** `DICT_5X5_50` (`50 × 50 mm`) ArUco homografi rektifikasyonu + MobileSAM + Depth Anything V2 ile en, boy, yükseklik ve hacim (cm³) hesabı.
- **3D Bin Packing & Koli Yönetimi:** 6 yönelimli 3D yerleşim motoru, `%90` pratik doluluk sınırı, ağırlık kapasite kontrolü, MSSQL satır kilidi (`WITH (UPDLOCK, ROWLOCK)`), koli açma / mühürleme / sevk akışları ve denetim kaydı (`AuditLogs`).
- **Barkod & QR Etiketleme:** EAN-13 ürün barkodu (otomatik `200` önekli dahili kod üretimi dahil) ve `BOX-YYYYMMDD-XXXXX` koli QR kodları (PNG & PDF çıktı).
- **Tek Tıkla Başlatma (`baslat.bat`):** Komut yazmadan tek tıkla ortam kurulumu, model indirme, MSSQL hazırlığı, LAN IP gösterimi ve pencere kapatıldığında tam durdurma.

---

## 1. Ön Gereksinimler

Projeyi sıfırdan çalıştırmadan önce bilgisayarınızda aşağıdakilerin kurulu olması gerekir:

| Bileşen | Sürüm / Açıklama | İndirme / Kurulum |
| :--- | :--- | :--- |
| **Python** | **3.10 – 3.12** (*"Add Python to PATH"* işaretli olmalı) | [python.org/downloads](https://www.python.org/downloads/) |
| **Microsoft SQL Server** | Yerel (`MSSQLSERVER` / `SQLEXPRESS`) veya erişilebilir uzak MSSQL sunucusu | [SQL Server Express / Developer](https://www.microsoft.com/sql-server/sql-server-downloads) |
| **ODBC Driver 18 for SQL Server** | Python `pyodbc` bağlantısı için zorunlu | [Microsoft ODBC Driver 18](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server) |
| **.NET 10 SDK + MAUI** *(Mobil uygulama derlenecekse)* | `.NET 10` SDK ve `maui` iş yükü | `dotnet workload install maui` |

---

## 2. Sıfırdan Kurulum ve Tek Tıkla Başlatma (Windows)

### Adım 1 — Repoyu İndirin
```bash
git clone <repo-url>
cd 2_Backend_FastAPI
```

### Adım 2 — MSSQL Bağlantısını Yapılandırın (Gerekirse)
Yerel bilgisayarınızda standart **SQL Server (`MSSQLSERVER`)** ve **Windows Authentication** kullanıyorsanız ek bir ayar yapmanıza gerek yoktur; `baslat.bat` ilk çalıştırmada `.env` dosyasını otomatik oluşturur.

Eğer **SQL Server Express (`localhost\SQLEXPRESS`)**, uzak sunucu veya **SQL kullanıcı adı/parolası (`sa` vb.)** kullanıyorsanız `.env.example` dosyasını `.env` olarak kopyalayıp düzenleyin:

```ini
# Yerel SQL Server Express örneği:
MSSQL_SERVER=localhost\SQLEXPRESS
MSSQL_DATABASE=SmartWarehouseDB
MSSQL_TRUSTED_CONNECTION=true

# SQL kullanıcı adı & parola ile bağlanmak için:
# MSSQL_TRUSTED_CONNECTION=false
# MSSQL_USERNAME=sa
# MSSQL_PASSWORD=GucluParola123!
# MSSQL_PORT=1433
```

### Adım 3 — `baslat.bat` Dosyasına Çift Tıklayın
Proje klasöründeki **`baslat.bat`** dosyasına çift tıklamanız yeterlidir. Betik sırasıyla şunları **otomatik** yapar:

1. `.env` yoksa `.env.example` şablonundan oluşturur.
2. İlk çalıştırmada `.venv` sanal ortamını kurar ve `requirements.txt` bağımlılıklarını yükler (~1–2 dakika; sonraki açılışlarda bu adımı atlayıp ~3–4 saniyede açılır).
3. `models/` klasöründe eksik olan 3 yapay zeka ONNX modelini (~72 MB) indirir:
   - `mobile_sam.encoder.onnx`
   - `mobile_sam.decoder.onnx`
   - `depth_anything_v2_small.onnx`
4. MSSQL sunucusuna bağlanır; `SmartWarehouseDB` veritabanı yoksa `Turkish_CI_AS` sıralamasıyla otomatik oluşturur, tabloları ve örnek başlangıç verilerini yükler.
5. Backend sunucusunu `0.0.0.0:8000` üzerinde başlatır ve konsolda **mobil cihazın bağlanacağı LAN IP adresini** gösterir:
   - Mobil bağlantı adresi: `http://<BILGISAYAR-LAN-IP>:8000`
   - Sağlık kontrolü: `http://<BILGISAYAR-LAN-IP>:8000/health`
   - Swagger API arayüzü: `http://localhost:8000/docs`

### Uygulamayı Kapatma
- Konsol penceresinde **`Q`** (veya `ESC`) tuşuna basın **ya da** pencerenin sağ üstündeki **`X`** kapatma butonuna tıklayın.
- Sunucu anında ve temiz şekilde kapanır; arka planda çalışan hiçbir Python/Uvicorn süreci kalmaz.

<details>
<summary>Manuel (Komut Satırı / Linux-macOS) Çalıştırma Adımları</summary>

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate | Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # Kendi MSSQL bilgilerinizi düzenleyin
python -m tools.download_mobilesam
python -m tools.seed_db       # Veya: alembic upgrade head
uvicorn backend_service:app --host 0.0.0.0 --port 8000
```

</details>

---

## 3. Mobil Uygulama (.NET 10 MAUI) Derleme ve LAN Bağlantısı

Mobil istemci `SmartWarehouseApp/` klasöründe yer alır ve **.NET 10** hedefler (`net10.0-android`, `net10.0-ios`, `net10.0-windows10.0.19041.0`).

### Derleme ve Cihaza Yükleme
1. `.NET 10 SDK` ve MAUI iş yükünü kurun:
   ```bash
   dotnet workload install maui
   ```
2. Android için derleyin (veya Visual Studio üzerinden doğrudan USB ile bağlı telefona dağıtın):
   ```bash
   dotnet build SmartWarehouseApp/SmartWarehouseApp.csproj -f net10.0-android
   ```

### Telefondan Backend'e Bağlanma
1. Telefon ile backend'in çalıştığı bilgisayar **aynı Wi-Fi ağına** bağlı olmalıdır.
2. Bilgisayarda `baslat.bat` çalışırken ekranda görünen **Mobil Uygulama (LAN) Adresi**ni not alın (ör. `http://192.168.1.42:8000`).
3. Mobil uygulamada **Ayarlar** sekmesini açın, adresi yapıştırın ve **Bağlantıyı Test Et** butonuna basın.
4. `database_dialect: mssql` ve `ai_models_ready: true` doğrulandığında ölçüm ve koli işlemleri kullanıma hazırdır.

> **Güvenlik Notu:** Debug derlemelerinde yerel ağ (HTTP) bağlantıları `network_security_config_debug.xml` ile herhangi bir LAN IP'si için otomatik izinlidir (XML düzenlemeniz gerekmez). Release (üretim) derlemelerinde `network_security_config.xml` gereği **HTTPS** zorunludur.

---

## 4. ArUco 5×5 cm Referans Kartı ve Çekim Kuralları

Doğru milimetrik ölçüm için ArUco kartının fiziksel boyutu ve çekim açısı kritiktir:

### Kartı Yazdırma
- **`assets/aruco/aruco_marker_50mm.pdf`** (veya `assets/aruco/aruco.docx`) dosyasını yazdırın.
- Yazdırma ayarlarında ölçek mutlaka **%100 (Gerçek Boyut / Actual Size — "Sayfaya Sığdır" kapalı)** olmalıdır.
- Çıktı aldıktan sonra **siyah dış karenin tam `50.0 × 50.0 mm`** (5 × 5 cm) olduğunu cetvelle doğrulayın. Etrafındaki 10 mm beyaz boşluk (*quiet zone*) kesilmemelidir.

### Zorunlu Çekim (Koplanarite) Kuralları
1. **Üst (Kuşbakışı) Çekim:**
   - Kamera ürüne yukarıdan dik bakacak şekilde çekin.
   - ArUco kartını zemine değil, **ürünün üst yüzeyiyle aynı yükseklik düzlemine** yerleştirin (zeminde bırakılırsa kamera mesafesine bağlı paralaks büyüme hatası oluşur).
2. **Yan (Profil) Çekim:**
   - ArUco kartını ürünün **ön yüzüyle aynı derinlik düzleminde** ve zemine dik olarak yerleştirin.
   - Kartın 4 siyah köşesi tamamen görünür ve parlamadan uzak olmalıdır.
3. **Otomatik Kalite Kontrolleri:**
   - ArUco kartı algılanamazsa veya ölçülen boyutlar `1 cm – 300 cm` dışındaysa sunucu `HTTP 422` ile ölçümü reddeder.
   - Üst ve yan görüntüler arasındaki ortak kenar farkı `%3`'ü aşarsa yanıtta uyarı (`warnings`) döner ve güven skoru (`confidence`) düşürülür.

---

## 5. Sık Karşılaşılan Hatalar ve Çözümleri

### 1. Telefondan bilgisayara bağlanılamıyor (Timeout / Bağlantı Reddedildi)
- **Windows Güvenlik Duvarı (Firewall):** İlk bağlantıda Windows Defender Firewall TCP `8000` portunu engelleyebilir. Açılan pencerede **Özel Ağlar (Private Networks)** için *"İzin ver"* deyin veya yönetici PowerShell'de şu kuralı ekleyin:
  ```powershell
  New-NetFirewallRule -DisplayName "SmartWarehouse FastAPI 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
  ```
- **Ağ Profili:** Bilgisayar ve telefonun aynı Wi-Fi'da olduğundan ve modemde *"AP Isolation / İstemci İzolasyonu"* kapalı olduğundan emin olun.
- **Doğrulama:** Telefonun tarayıcısında `http://<LAN-IP>:8000/health` adresini açtığınızda JSON yanıtı görünmelidir.

### 2. MSSQL'e bağlanılamıyor (`Login timeout expired` / `error 10061` / `Server is not found`)
- **SQL Server Servisi:** Windows Hizmetler (`services.msc`) ekranında **SQL Server (`MSSQLSERVER` veya `SQLEXPRESS`)** servisinin *"Çalışıyor"* durumda olduğunu doğrulayın.
- **SQLEXPRESS Kullanıcıları:** `.env` dosyasında `MSSQL_SERVER=localhost\SQLEXPRESS` olarak değiştirin.
- **Yerel Bağlantıda Port 1433:** Yerel SQL Server'da TCP/IP kapalıysa `.env` dosyasında `MSSQL_PORT` satırını yorumda (`# MSSQL_PORT=1433`) bırakın; böylece ODBC Driver 18 yerel *Shared Memory / Named Pipes* üzerinden sorunsuz bağlanır. Uzak sunucu kullanıyorsanız SQL Server Configuration Manager'dan TCP/IP'yi etkinleştirip `MSSQL_PORT=1433` tanımlayın.

### 3. `ODBC Driver 18 for SQL Server` bulunamadı (`IM002`)
- [Microsoft ODBC Driver 18 for SQL Server (x64)](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server) kurun.
- Sistemde yalnızca Driver 17 kuruluysa `.env` dosyasında `MSSQL_DRIVER=ODBC Driver 17 for SQL Server` yazabilirsiniz.

### 4. `8000 portu başka bir program tarafından kullanılıyor`
- Açık kalmış başka bir sunucu penceresi varsa kapatın veya `.env` dosyasında `BACKEND_PORT=8001` yapıp `baslat.bat`'ı tekrar çalıştırın (mobil uygulamada da yeni portu güncelleyin).

### 5. Yapay zeka modelleri indirilemiyor veya eksik uyarısı
- `baslat.bat` açılışta eksik modelleri otomatik indirir; kurumsal ağ/proxy nedeniyle indirme yarıda kaldıysa internet erişimi olan bir ağda şu komutu elle çalıştırabilirsiniz:
  ```bash
  .venv\Scripts\python.exe -m tools.download_mobilesam
  ```
- Üç dosyanın da `models/` altında bulunduğunu doğrulayın (`mobile_sam.encoder.onnx`, `mobile_sam.decoder.onnx`, `depth_anything_v2_small.onnx`).

---

## 6. Geliştirici Araçları ve Proje Yapısı

```text
2_Backend_FastAPI/
├── baslat.bat                        # Windows tek tıkla hızlı başlatıcı
├── backend_service.py                # FastAPI / Uvicorn giriş noktası
├── requirements.txt                  # Python bağımlılıkları
├── alembic.ini                       # Alembic migration yapılandırması
├── .env.example                      # MSSQL ve sunucu ortam değişkeni şablonu
├── README.md                         # Ana proje kılavuzu
├── app/                              # FastAPI çekirdek (core, db, routers, schemas, services)
├── alembic/                          # MSSQL şema migrasyonları
├── database/                         # database_schema.sql (T-SQL tablo, görünüm ve saklı yordamlar)
├── docs/                             # PROJE_MIMARISI_VE_KURULUM.md (detaylı mimari ve API rehberi)
├── assets/
│   ├── aruco/                        # Baskıya hazır 50x50 mm ArUco (PDF, DOCX, PNG)
│   └── samples/                      # Örnek test görselleri (üst/yan ve barkod)
├── tools/                            # launcher, seed_db, check_db, download_mobilesam, generate_labels
├── tests/                            # Pytest birim ve MSSQL/API entegrasyon testleri
└── SmartWarehouseApp/                # .NET 10 MAUI mobil/masaüstü istemci
```

### Faydalı Komutlar
```bash
# Tüm birim ve MSSQL/API testlerini çalıştır
.venv\Scripts\pytest.exe -q

# MSSQL veritabanı hacim/ağırlık/barkod tutarlılığını denetle
.venv\Scripts\python.exe -m tools.check_db
.venv\Scripts\python.exe -m tools.check_db --fix

# ArUco ve örnek etiketleri yeniden üret
.venv\Scripts\python.exe -m tools.generate_labels
```

Tüm REST API uç noktaları, 3D Bin Packing detayları ve teknik mimari açıklamaları için [docs/PROJE_MIMARISI_VE_KURULUM.md](docs/PROJE_MIMARISI_VE_KURULUM.md) dosyasına bakabilirsiniz.
