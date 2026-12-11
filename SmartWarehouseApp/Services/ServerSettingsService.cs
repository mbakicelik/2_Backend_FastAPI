using System;
using Microsoft.Maui.Devices;
using Microsoft.Maui.Storage;

namespace SmartWarehouse.Client.Services;

public interface IServerSettingsService
{
    string ApiBaseUrl { get; set; }
    string ApiKey { get; set; }
    Uri GetValidatedBaseUri();
}

/// <summary>
/// P0-5: Sunucu adresini ortam değişkeni yerine Preferences ile cihazda saklar.
/// Varsayılan adres yalnızca derleme yapılandırmasına göre (Debug vs Release) belirlenir.
/// </summary>
public class ServerSettingsService : IServerSettingsService
{
    private const string BaseUrlKey = "smartwarehouse_api_base_url";
    private const string ApiKeyPref = "smartwarehouse_api_key";

    public string ApiBaseUrl
    {
        get => Preferences.Default.Get(BaseUrlKey, GetDefaultBaseUrl());
        set
        {
            var cleaned = (value ?? string.Empty).Trim().TrimEnd('/');
            Preferences.Default.Set(BaseUrlKey, cleaned);
        }
    }

    public string ApiKey
    {
        get => Preferences.Default.Get(ApiKeyPref, string.Empty);
        set => Preferences.Default.Set(ApiKeyPref, (value ?? string.Empty).Trim());
    }

    public Uri GetValidatedBaseUri()
    {
        var raw = ApiBaseUrl;
        if (Uri.TryCreate(raw, UriKind.Absolute, out var uri) &&
            (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps))
        {
            return uri;
        }
        throw new InvalidOperationException(
            $"Geçersiz sunucu adresi: '{raw}'. Lütfen Ayarlar sekmesinden http:// veya https:// ile başlayan geçerli bir adres giriniz.");
    }

    private static string GetDefaultBaseUrl()
    {
#if DEBUG
        if (DeviceInfo.Platform == DevicePlatform.Android)
        {
            return DeviceInfo.DeviceType == DeviceType.Virtual
                ? "http://10.0.2.2:8000"
                : "http://192.168.1.100:8000";
        }
        return "http://127.0.0.1:8000";
#else
        return "https://depo-api.ornek.local";
#endif
    }
}
