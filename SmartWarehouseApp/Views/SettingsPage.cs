using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// P0-5: Uygulama içi Sunucu Ayarları ekranı (Preferences + GET /health bağlantı testi).
/// </summary>
public class SettingsPage : ContentPage
{
    public SettingsPage(SettingsViewModel viewModel)
    {
        BindingContext = viewModel;
        Title = "Ayarlar";

        var urlEntry = new Entry { Placeholder = "Örn: http://192.168.1.50:8000 veya https://depo.sirket.com", Keyboard = Keyboard.Url };
        urlEntry.SetBinding(Entry.TextProperty, nameof(SettingsViewModel.ApiBaseUrl));
        SemanticProperties.SetDescription(urlEntry, "Backend API sunucu adresi");

        var keyEntry = new Entry { Placeholder = "API Anahtarı (sunucuda tanımlıysa)", IsPassword = true };
        keyEntry.SetBinding(Entry.TextProperty, nameof(SettingsViewModel.ApiKey));
        SemanticProperties.SetDescription(keyEntry, "İsteğe bağlı X-API-Key güvenlik anahtarı");

        var saveBtn = new Button { Text = "Ayarları Kaydet", Command = viewModel.SaveSettingsCommand, BackgroundColor = Color.FromArgb("#1E3A5F"), TextColor = Colors.White };
        var testBtn = new Button { Text = "Bağlantıyı Test Et (GET /health)", Command = viewModel.TestConnectionCommand, BackgroundColor = Color.FromArgb("#047857"), TextColor = Colors.White, FontAttributes = FontAttributes.Bold };

        var testResultLbl = new Label { FontSize = 13, TextColor = Color.FromArgb("#0F766E") };
        testResultLbl.SetBinding(Label.TextProperty, nameof(SettingsViewModel.ConnectionTestResult));

        var statusLbl = new Label { FontSize = 13 };
        statusLbl.SetBinding(Label.TextProperty, nameof(SettingsViewModel.StatusMessage));

        var logPathLbl = new Label { FontSize = 11, TextColor = Colors.Gray };
        logPathLbl.SetBinding(Label.TextProperty, nameof(SettingsViewModel.LogFilePath), stringFormat: "Günlük dosyası: {0}");

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = 16,
                Spacing = 12,
                Children =
                {
                    new Label { Text = "Sunucu ve Bağlantı Ayarları", FontSize = 18, FontAttributes = FontAttributes.Bold },
                    new Label { Text = "Fiziksel Android/iOS cihazlarda backend bilgisayarınızla aynı Wi-Fi ağındaki LAN IP adresini (veya üretimde HTTPS adresini) giriniz.", FontSize = 12, TextColor = Colors.DarkSlateGray },
                    new Label { Text = "Backend Sunucu Adresi" }, urlEntry,
                    new Label { Text = "API Anahtarı (Opsiyonel)" }, keyEntry,
                    saveBtn, testBtn, testResultLbl, statusLbl, logPathLbl
                }
            }
        };
    }
}
