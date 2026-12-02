using System;
using CommunityToolkit.Maui;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Polly;
using Polly.Extensions.Http;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.ViewModels;
using SmartWarehouse.Client.Views;
using ZXing.Net.Maui.Controls;

namespace SmartWarehouse.Client;

public static class MauiProgram
{
    public static MauiApp CreateMauiApp()
    {
        var builder = MauiApp.CreateBuilder();
        builder
            .UseMauiApp<App>()
            .UseMauiCommunityToolkitCamera()
            .UseBarcodeReader();

#if DEBUG
        builder.Logging.AddDebug();
#endif

        // Kalıcı dosya günlüğü ve sunucu ayarları (P0-5, P0-6)
        builder.Services.AddSingleton<IFileLoggerService, FileLoggerService>();
        builder.Services.AddSingleton<IServerSettingsService, ServerSettingsService>();

        // P2-7: IHttpClientFactory + Polly üstel geri çekilmeli yeniden deneme politikası
        builder.Services
            .AddHttpClient<IWarehouseApiService, WarehouseApiService>(client =>
            {
                client.Timeout = TimeSpan.FromSeconds(35);
            })
            .AddPolicyHandler(GetRetryPolicy());

        // ViewModels (Transient: Android Activity yeniden oluşturulduğunda durum çakışmasını önler)
        builder.Services.AddTransient<ProductMeasurementViewModel>();
        builder.Services.AddTransient<BoxTypeManagementViewModel>();
        builder.Services.AddTransient<BoxPackingViewModel>();
        builder.Services.AddTransient<InquiryAndCorrectionViewModel>();
        builder.Services.AddTransient<SettingsViewModel>();

        // Views & Shell (P2-4: Singleton TabbedPage yerine Transient Shell)
        builder.Services.AddTransient<ProductMeasurementPage>();
        builder.Services.AddTransient<BoxTypeManagementPage>();
        builder.Services.AddTransient<BoxPackingPage>();
        builder.Services.AddTransient<InquiryAndCorrectionPage>();
        builder.Services.AddTransient<SettingsPage>();
        builder.Services.AddTransient<AppShell>();

        return builder.Build();
    }

    private static IAsyncPolicy<HttpResponseMessage> GetRetryPolicy() =>
        HttpPolicyExtensions
            .HandleTransientHttpError()
            .WaitAndRetryAsync(2, attempt => TimeSpan.FromMilliseconds(350 * Math.Pow(2, attempt)));
}