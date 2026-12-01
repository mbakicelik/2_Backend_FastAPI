using System;
using System.Threading.Tasks;
using System.Windows.Input;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.ViewModels;

/// <summary>
/// P0-5: Sunucu Ayarları ekranı ViewModel'i.
/// Preferences ile saklama ve GET /health üzerinden canlı bağlantı testi sağlar.
/// </summary>
public class SettingsViewModel : BaseViewModel
{
    private readonly IServerSettingsService _settings;
    private readonly IWarehouseApiService _apiService;
    private string _apiBaseUrl;
    private string _apiKey;
    private string _connectionTestResult = string.Empty;

    public SettingsViewModel(
        IServerSettingsService settings,
        IWarehouseApiService apiService,
        IFileLoggerService logger) : base(logger)
    {
        _settings = settings;
        _apiService = apiService;
        _apiBaseUrl = _settings.ApiBaseUrl;
        _apiKey = _settings.ApiKey;

        SaveSettingsCommand = new SafeAsyncRelayCommand(SaveSettingsAsync, ex => HandleCommandError(ex, "Ayarlar kaydedilemedi"));
        TestConnectionCommand = new SafeAsyncRelayCommand(TestConnectionAsync, ex => HandleCommandError(ex, "Bağlantı testi başarısız"));
    }

    public string ApiBaseUrl { get => _apiBaseUrl; set => SetProperty(ref _apiBaseUrl, value); }
    public string ApiKey { get => _apiKey; set => SetProperty(ref _apiKey, value); }
    public string ConnectionTestResult { get => _connectionTestResult; set => SetProperty(ref _connectionTestResult, value); }
    public string LogFilePath => Logger?.LogFilePath ?? string.Empty;

    public ICommand SaveSettingsCommand { get; }
    public ICommand TestConnectionCommand { get; }

    private Task SaveSettingsAsync()
    {
        _settings.ApiBaseUrl = ApiBaseUrl;
        _settings.ApiKey = ApiKey;
        var uri = _settings.GetValidatedBaseUri();
        StatusMessage = $"Sunucu ayarları kaydedildi: {uri}";
        return Task.CompletedTask;
    }

    private async Task TestConnectionAsync()
    {
        await SaveSettingsAsync();
        try
        {
            IsBusy = true;
            ConnectionTestResult = "Sunucuya bağlanılıyor (/health)...";
            var health = await _apiService.CheckHealthAsync();
            var dbState = health.DatabaseConnected == true ? "Bağlı" : "Bilinmiyor / Kapalı";
            ConnectionTestResult = $"BAĞLANTI BAŞARILI — Durum: {health.Status} | Kalibrasyon: {health.CalibrationMode} ({health.MarkerSizeMm} mm) | Veritabanı: {dbState}";
            StatusMessage = "Sunucu erişilebilir.";
        }
        finally
        {
            IsBusy = false;
        }
    }
}
