"""Hızlı başlatma (baslat.bat) için sunucu başlatıcı ve LAN IP bilgi paneli (Yalnızca MSSQL + Tam AI).

Özellikler:
- Yalnızca Microsoft SQL Server (MSSQL) bağlantısı kullanır; hedef veritabanı yoksa otomatik oluşturur.
- Zorunlu yapay zeka ONNX modellerinin (MobileSAM + Depth Anything V2 Small) eksiksiz olduğunu doğrular.
- Aktif yerel ağ (LAN) IPv4 adreslerini otomatik tespit eder ve mobil bağlantı adresini gösterir.
- Port çakışmasını başlatmadan önce kontrol eder.
- Uvicorn'u aynı süreç (in-process) içinde çalıştırır; pencere kapatıldığında veya
  Q / ESC / Ctrl+C ile durdurulduğunda arka planda hiçbir süreç bırakmaz.
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
from typing import List

from sqlalchemy.engine import make_url

from app.core.config import get_settings, load_dotenv_if_present, validate_mssql_url
from tools.download_mobilesam import are_all_models_present, download_mobilesam_models, missing_model_files
from tools.seed_db import ensure_mssql_database_exists


def detect_lan_ipv4_addresses() -> List[str]:
    """Makinenin yerel ağ (LAN) IPv4 adreslerini öncelik sırasıyla döndürür."""
    ips: List[str] = []

    for target in (("8.8.8.8", 80), ("192.0.2.1", 80)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(target)
            candidate = sock.getsockname()[0]
            if candidate and not candidate.startswith(("127.", "169.254.")):
                if candidate not in ips:
                    ips.append(candidate)
                break
        except OSError:
            continue
        finally:
            sock.close()

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidate = str(info[4][0])
            if candidate and not candidate.startswith(("127.", "169.254.")):
                if candidate not in ips:
                    ips.append(candidate)
    except OSError:
        pass

    return ips


def is_port_available(host: str, port: int) -> bool:
    """Belirtilen host:port kombinasyonunun dinlemeye uygun olup olmadığını kontrol eder."""
    bind_host = "0.0.0.0" if host in ("", "0.0.0.0") else host
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((bind_host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def describe_database_mode(database_url: str) -> str:
    """Parola sızdırmadan aktif MSSQL bağlantısını özetler."""
    parsed = make_url(validate_mssql_url(database_url))
    host = parsed.host or "localhost"
    port_suffix = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.database or "SmartWarehouseDB"
    return f"MSSQL ({host}{port_suffix} / {db_name})"


def print_banner(host: str, port: int, lan_ips: List[str], db_desc: str, ai_desc: str) -> None:
    line = "=" * 68
    print(f"\n{line}")
    print("  AKILLI DEPO / KOLİ YÖNETİM SİSTEMİ - FASTAPI BACKEND (MSSQL)")
    print(line)
    if lan_ips:
        print(f"  Mobil Uygulama (LAN) Adresi : http://{lan_ips[0]}:{port}")
        for extra_ip in lan_ips[1:]:
            print(f"  Alternatif LAN Adresi       : http://{extra_ip}:{port}")
        print(f"  Sağlık Kontrolü (Mobil)     : http://{lan_ips[0]}:{port}/health")
    else:
        print("  Mobil Uygulama (LAN) Adresi : (Yerel ağ IP'si tespit edilemedi)")
    print(f"  Yerel Adres                 : http://localhost:{port}")
    print(f"  API Dokümantasyonu (Swagger): http://localhost:{port}/docs")
    print(f"  Dinleme Arayüzü             : {host}:{port}")
    print(f"  Veritabanı                  : {db_desc}")
    print(f"  Yapay Zeka Modelleri        : {ai_desc}")
    print(line)
    print("  [BİLGİ] Mobilden ilk bağlantıda Windows Güvenlik Duvarı")
    print(f"          TCP {port} portuna izin isteyebilir ('İzin ver' seçin).")
    print("  [KAPAT] Durdurmak için [Q] tuşuna basın veya pencereyi (X) kapatın.")
    print(f"{line}\n", flush=True)


def _start_windows_key_watcher(server: object, stop_event: threading.Event) -> None:
    """Windows konsolunda Q veya ESC tuşuna basıldığında sunucuyu temizce durdurur."""
    if os.name != "nt" or not sys.stdin or not sys.stdin.isatty():
        return

    import msvcrt

    def _watch() -> None:
        while not stop_event.is_set():
            try:
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in ("q", "Q", "\x1b"):
                        print(
                            "\n[BİLGİ] Kapatma komutu alındı, sunucu temizce durduruluyor...",
                            flush=True,
                        )
                        setattr(server, "should_exit", True)
                        return
            except Exception:
                return
            time.sleep(0.15)

    t = threading.Thread(target=_watch, name="launcher-key-watcher", daemon=True)
    t.start()


def main() -> int:
    load_dotenv_if_present()
    try:
        settings = get_settings()
        db_url = validate_mssql_url(settings.database_url)
    except Exception as exc:
        print(f"\n[HATA] MSSQL yapılandırma hatası: {exc}")
        print("       Lütfen proje kökündeki .env dosyasındaki MSSQL ayarlarını kontrol edin.\n")
        return 1

    host = os.getenv("BACKEND_HOST", "").strip() or "0.0.0.0"
    port = settings.backend_port

    if not is_port_available(host, port):
        print(f"\n[HATA] {port} portu şu anda başka bir program tarafından kullanılıyor!")
        print("       Önceki bir sunucu penceresi açıksa kapatın veya .env dosyasında")
        print("       BACKEND_PORT değerini değiştirip tekrar deneyin.\n")
        return 1

    # 1) Zorunlu yapay zeka ONNX modelleri kontrolü / eksikse otomatik indirme
    if not are_all_models_present():
        missing = missing_model_files()
        print(f"[BİLGİ] Eksik yapay zeka modelleri indiriliyor: {', '.join(missing)}", flush=True)
        try:
            download_mobilesam_models()
        except Exception as exc:
            print(f"\n[HATA] Yapay zeka modelleri indirilemedi: {exc}")
            print("       İnternet bağlantınızı kontrol edip tekrar deneyin.\n")
            return 1

    # 2) MSSQL sunucu bağlantısı ve hedef veritabanı kontrolü
    print("[BİLGİ] MSSQL sunucusu ve hedef veritabanı doğrulanıyor...", flush=True)
    try:
        ensure_mssql_database_exists(db_url)
    except Exception as exc:
        print(f"\n[HATA] MSSQL sunucusuna bağlanılamadı: {exc}")
        print("       Kontrol listesi:")
        print("         1) SQL Server (MSSQLSERVER / SQLEXPRESS) Windows servisi çalışıyor mu?")
        print("         2) ODBC Driver 18 for SQL Server kurulu mu?")
        print("         3) .env dosyasındaki MSSQL_SERVER / MSSQL_DATABASE / kimlik bilgileri doğru mu?\n")
        return 1

    lan_ips = detect_lan_ipv4_addresses()
    db_desc = describe_database_mode(db_url)
    ai_desc = "MobileSAM-ONNX + DepthAnythingV2-Small (Aktif)"
    print_banner(host, port, lan_ips, db_desc, ai_desc)

    import uvicorn

    config = uvicorn.Config(
        "backend_service:app",
        host=host,
        port=port,
        reload=False,
        log_level="info",
    )
    server = uvicorn.Server(config)

    stop_event = threading.Event()
    _start_windows_key_watcher(server, stop_event)

    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()

    print("\n[OK] Sunucu durduruldu. Uygulama artık arka planda çalışmıyor.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
