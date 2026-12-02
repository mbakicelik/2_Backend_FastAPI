using System;
using System.Threading.Tasks;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Maui;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.Views;

namespace SmartWarehouse.Client;

public partial class App : Application
{
    private readonly IServiceProvider _serviceProvider;
    private readonly IFileLoggerService _fileLogger;

    public App(IServiceProvider serviceProvider, IFileLoggerService fileLogger)
    {
        InitializeComponent();
        _serviceProvider = serviceProvider ?? throw new ArgumentNullException(nameof(serviceProvider));
        _fileLogger = fileLogger ?? throw new ArgumentNullException(nameof(fileLogger));

        // P0-6: Release'de de kalıcı dosyaya yazan küresel istisna dinleyicileri
        AppDomain.CurrentDomain.UnhandledException += (_, e) =>
        {
            var ex = e.ExceptionObject as Exception;
            _fileLogger.Error("AppDomain.UnhandledException", ex);
        };

        TaskScheduler.UnobservedTaskException += (_, e) =>
        {
            _fileLogger.Error("TaskScheduler.UnobservedTaskException", e.Exception);
            e.SetObserved();
        };
    }

    protected override Window CreateWindow(IActivationState? activationState)
    {
        try
        {
            var shell = _serviceProvider.GetRequiredService<AppShell>();
            return new Window(shell)
            {
                Title = "Akıllı Ürün Hacim Ölçüm, Adresleme ve Koli Yönetim Sistemi"
            };
        }
        catch (Exception ex)
        {
            _fileLogger.Error("App.CreateWindow kritik başlangıç hatası", ex);
            var fallbackPage = new ContentPage
            {
                Title = "Başlangıç Hatası",
                Content = new ScrollView
                {
                    Content = new VerticalStackLayout
                    {
                        Padding = 20,
                        Spacing = 12,
                        Children =
                        {
                            new Label
                            {
                                Text = "Uygulama başlatılırken beklenmeyen bir hata oluştu.",
                                FontAttributes = FontAttributes.Bold,
                                TextColor = Colors.DarkRed
                            },
                            new Label
                            {
                                Text = $"Hata ayrıntısı günlük dosyasına kaydedildi: {_fileLogger.LogFilePath}",
                                FontSize = 13
                            },
                            new Label
                            {
                                Text = ex.Message,
                                FontSize = 12,
                                TextColor = Colors.Gray
                            }
                        }
                    }
                }
            };
            return new Window(fallbackPage);
        }
    }
}
