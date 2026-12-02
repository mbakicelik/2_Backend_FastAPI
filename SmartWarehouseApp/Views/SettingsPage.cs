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
        UiComponents.ApplyPageTheme(this);

        var urlEntry = new Entry
        {
            Placeholder = "http://127.0.0.1:8000 veya http://192.168.1.50:8000",
            Keyboard = Keyboard.Url
        };
        urlEntry.SetBinding(Entry.TextProperty, nameof(SettingsViewModel.ApiBaseUrl));
        SemanticProperties.SetDescription(urlEntry, "Backend API sunucu adresi");

        var keyEntry = new Entry
        {
            Placeholder = "Sunucuda tanımlıysa giriniz (opsiyonel)",
            IsPassword = true
        };
        keyEntry.SetBinding(Entry.TextProperty, nameof(SettingsViewModel.ApiKey));
        SemanticProperties.SetDescription(keyEntry, "İsteğe bağlı X-API-Key güvenlik anahtarı");

        var saveBtn = UiComponents.StyledButton("Ayarları Kaydet", UiComponents.BrandPrimary, height: 44, fontSize: 13);
        saveBtn.Command = viewModel.SaveSettingsCommand;

        var testBtn = UiComponents.StyledButton("Bağlantıyı Test Et", UiComponents.Emerald, height: 44, fontSize: 13);
        testBtn.Command = viewModel.TestConnectionCommand;

        var tipLbl = new Label
        {
            Text = "İpucu: USB kablosu (adb reverse) ile test ederken http://127.0.0.1:8000, Wi-Fi üzerinden bilgisayarınızın yerel IP adresini girin.",
            FontSize = 12,
            LineBreakMode = LineBreakMode.WordWrap
        };
        tipLbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextMutedLight, UiComponents.TextMutedDark);

        var connCard = UiComponents.Card(
            "Backend Sunucu Bağlantısı",
            null,
            UiComponents.LabeledField("Sunucu Adresi (URL)", urlEntry),
            UiComponents.LabeledField("API Anahtarı (Opsiyonel)", keyEntry),
            UiComponents.TwoColGrid(saveBtn, testBtn, spacing: 8),
            tipLbl);

        var testResultLbl = new Label
        {
            FontSize = 13,
            FontAttributes = FontAttributes.Bold,
            TextColor = UiComponents.Emerald,
            LineBreakMode = LineBreakMode.WordWrap
        };
        testResultLbl.SetBinding(Label.TextProperty, nameof(SettingsViewModel.ConnectionTestResult));

        var logPathLbl = new Label
        {
            FontSize = 11,
            LineBreakMode = LineBreakMode.WordWrap
        };
        logPathLbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextMutedLight, UiComponents.TextMutedDark);
        logPathLbl.SetBinding(Label.TextProperty, nameof(SettingsViewModel.LogFilePath), stringFormat: "Günlük dosyası: {0}");

        var diagCard = UiComponents.Card(
            "Bağlantı & Tanılama",
            null,
            testResultLbl,
            logPathLbl);

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = new Thickness(14, 12, 14, 24),
                Spacing = 12,
                Children =
                {
                    UiComponents.HeroHeader(
                        "SİSTEM YAPILANDIRMASI",
                        "Sunucu ve Bağlantı Ayarları",
                        "FastAPI arka uç adresini ve güvenlik anahtarını yapılandırın."),
                    UiComponents.StatusBanner(nameof(SettingsViewModel.StatusMessage), nameof(SettingsViewModel.IsBusy)),
                    connCard,
                    diagCard
                }
            }
        };
    }
}
