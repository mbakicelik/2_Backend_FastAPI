using System;
using System.IO;
using System.Threading.Tasks;
using Microsoft.Maui.ApplicationModel;
using Microsoft.Maui.Devices;
using Microsoft.Maui.Media;
using Microsoft.Maui.Storage;

namespace SmartWarehouse.Client.Services;

public record CapturedImageResult(
    byte[] Bytes,
    string ContentType,
    string FileName,
    string? ErrorMessage = null,
    bool RequestSystemCameraFallback = false,
    double? TapNormX = null,
    double? TapNormY = null,
    double? PreviewAspect = null,
    bool MarkerOnProduct = true,
    double? EstimatedPrimaryCm = null,
    double? EstimatedSecondaryCm = null)
{
    public bool IsSuccess => Bytes.Length > 0 && string.IsNullOrEmpty(ErrorMessage);
}

/// <summary>
/// P0-5, P0-6, P1-3: İzin denetimli, istisna ayrıştırmalı ve doğru MIME/Content-Type döndüren
/// kamera ve dosya seçici yardımcısı. Çıplak catch ile izin hatalarını asla yutmaz.
/// </summary>
public static class CameraMediaHelper
{
    public static async Task<(bool Granted, string? ErrorMessage)> EnsureCameraPermissionAsync(IFileLoggerService? logger = null)
    {
        try
        {
            var status = await MainThread.InvokeOnMainThreadAsync(async () =>
            {
                var current = await Permissions.CheckStatusAsync<Permissions.Camera>();
                if (current != PermissionStatus.Granted)
                {
                    current = await Permissions.RequestAsync<Permissions.Camera>();
                }
                return current;
            });

            if (status == PermissionStatus.Granted)
                return (true, null);

            return (false, "Kamera izni verilmedi. Lütfen uygulama ayarlarından kamera iznini açın veya 'Galeri' butonunu kullanın.");
        }
        catch (PermissionException ex)
        {
            logger?.Error("Kamera izin istisnası", ex);
            return (false, "Kamera izni alınamadı. Lütfen cihaz ayarlarından uygulama izinlerini kontrol edin.");
        }
        catch (Exception ex)
        {
            logger?.Error("Kamera izin denetimi hatası", ex);
            return (false, $"Kamera izni kontrol edilirken hata oluştu: {ex.Message}");
        }
    }

    public static async Task<CapturedImageResult> CaptureFromCameraAsync(string title, IFileLoggerService? logger = null)
    {
        try
        {
            // Android / iOS kamera izni denetimi
            var (granted, permError) = await EnsureCameraPermissionAsync(logger);
            if (!granted)
            {
                return new CapturedImageResult(
                    Array.Empty<byte>(), "image/jpeg", "photo.jpg",
                    permError ?? "Kamera izni reddedildi.");
            }

            if (!MediaPicker.Default.IsCaptureSupported)
            {
                var platformHint = DeviceInfo.Platform == DevicePlatform.WinUI
                    ? "Windows paketsiz (unpackaged) çalıştırmada MediaPicker.CapturePhotoAsync desteklenmeyebilir. Lütfen 'Dosyadan Seç' butonunu kullanın."
                    : "Bu cihazda kamera çekimi desteklenmiyor. Lütfen 'Dosyadan Seç' butonunu kullanın.";
                return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "photo.jpg", platformHint);
            }

            var photo = await MediaPicker.Default.CapturePhotoAsync(new MediaPickerOptions { Title = title });
            if (photo == null)
            {
                return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "photo.jpg", "Kamera çekimi iptal edildi.");
            }

            return await ReadFileResultAsync(photo);
        }
        catch (PermissionException ex)
        {
            logger?.Error("Kamera izin hatası", ex);
            return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "photo.jpg",
                "Kamera izni verilmediği için çekim başlatılamadı. Uygulama izinlerini kontrol edin.");
        }
        catch (FeatureNotSupportedException ex)
        {
            logger?.Error("Kamera desteklenmiyor", ex);
            return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "photo.jpg",
                "Bu cihaz/platform doğrudan kamera çekimini desteklemiyor. Dosyadan görsel seçebilirsiniz.");
        }
        catch (OperationCanceledException)
        {
            return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "photo.jpg", "Kamera çekimi kullanıcı tarafından iptal edildi.");
        }
        catch (Exception ex)
        {
            logger?.Error("Beklenmeyen kamera hatası", ex);
            return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "photo.jpg",
                $"Kamera açılırken hata oluştu: {ex.Message}");
        }
    }

    public static async Task<CapturedImageResult> PickFromFileAsync(string title, IFileLoggerService? logger = null)
    {
        try
        {
            var file = await FilePicker.Default.PickAsync(new PickOptions
            {
                PickerTitle = title,
                FileTypes = FilePickerFileType.Images
            });
            if (file == null)
            {
                return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "image.jpg", "Dosya seçimi iptal edildi.");
            }
            return await ReadFileResultAsync(file);
        }
        catch (PermissionException ex)
        {
            logger?.Error("Depolama izin hatası", ex);
            return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "image.jpg",
                "Galeri/dosya erişim izni reddedildi. Lütfen uygulama izinlerinden fotoğraf erişimine izin verin.");
        }
        catch (OperationCanceledException)
        {
            return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "image.jpg", "Dosya seçimi iptal edildi.");
        }
        catch (Exception ex)
        {
            logger?.Error("Dosya seçim hatası", ex);
            return new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "image.jpg",
                $"Görsel dosyası okunamadı: {ex.Message}");
        }
    }

    private static async Task<CapturedImageResult> ReadFileResultAsync(FileResult file)
    {
        using Stream stream = await file.OpenReadAsync();
        using var ms = new MemoryStream();
        await stream.CopyToAsync(ms);
        var bytes = ms.ToArray();
        var (contentType, fileName) = DetectContentType(bytes, file.FileName);
        return new CapturedImageResult(bytes, contentType, fileName);
    }

    public static (string ContentType, string FileName) DetectContentType(byte[] bytes, string? originalName)
    {
        // P1-3: Gerçek dosya başlığına (magic bytes) göre doğru Content-Type belirle
        if (bytes.Length >= 8 && bytes[0] == 0x89 && bytes[1] == 0x50 && bytes[2] == 0x4E && bytes[3] == 0x47)
            return ("image/png", string.IsNullOrWhiteSpace(originalName) ? "image.png" : originalName);
        if (bytes.Length >= 3 && bytes[0] == 0xFF && bytes[1] == 0xD8 && bytes[2] == 0xFF)
            return ("image/jpeg", string.IsNullOrWhiteSpace(originalName) ? "image.jpg" : originalName);
        if (bytes.Length >= 12 && bytes[0] == 0x52 && bytes[1] == 0x49 && bytes[8] == 0x57 && bytes[9] == 0x45)
            return ("image/webp", string.IsNullOrWhiteSpace(originalName) ? "image.webp" : originalName);

        var ext = Path.GetExtension(originalName ?? "").ToLowerInvariant();
        return ext == ".png"
            ? ("image/png", originalName ?? "image.png")
            : ("image/jpeg", string.IsNullOrWhiteSpace(originalName) ? "image.jpg" : originalName);
    }
}
