using System;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Converters;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class ProductMeasurementPage : ContentPage
{
    private readonly ProductMeasurementViewModel _vm;
    private readonly IFileLoggerService _logger;
    private static readonly TurkishDecimalConverter DecimalConv = new();

    public ProductMeasurementPage(ProductMeasurementViewModel viewModel, IFileLoggerService logger)
    {
        _vm = viewModel;
        _logger = logger;
        BindingContext = _vm;
        Title = "Ürün Ölçüm";

        var liveTopBtn = new Button { Text = "Canlı Kamera: Üst Görsel (Kılavuzlu)", BackgroundColor = Color.FromArgb("#1E3A5F"), TextColor = Colors.White };
        SemanticProperties.SetDescription(liveTopBtn, "ArUco kılavuzlu canlı kamera ile üst fotoğraf çeker");
        liveTopBtn.Clicked += async (_, _) => await CaptureLiveAsync(isTop: true);

        var pickTopBtn = new Button { Text = "Dosyadan Üst Görsel", Command = _vm.PickTopFileCommand };

        var liveSideBtn = new Button { Text = "Canlı Kamera: Yan Görsel (Kılavuzlu)", BackgroundColor = Color.FromArgb("#1E3A5F"), TextColor = Colors.White };
        SemanticProperties.SetDescription(liveSideBtn, "ArUco kılavuzlu canlı kamera ile yan profil fotoğrafı çeker");
        liveSideBtn.Clicked += async (_, _) => await CaptureLiveAsync(isTop: false);

        var pickSideBtn = new Button { Text = "Dosyadan Yan Görsel", Command = _vm.PickSideFileCommand };

        var analyzeBtn = new Button { Text = "5x5 ArUco ile Boyutları Çözümle", Command = _vm.AnalyzeDualImagesCommand, BackgroundColor = Color.FromArgb("#047857"), TextColor = Colors.White, FontAttributes = FontAttributes.Bold };

        var liveScanBtn = new Button { Text = "Canlı Barkod Oku (Cihaz İçi)", BackgroundColor = Color.FromArgb("#2563EB"), TextColor = Colors.White };
        liveScanBtn.Clicked += async (_, _) => await ScanBarcodeLiveAsync();

        var serverScanBtn = new Button { Text = "Sunucu Yedek Barkod Oku", Command = _vm.ScanBarcodeViaCameraCommand };

        var codeEntry = new Entry { Placeholder = "Ürün Kodu (örn. PRD-001)" };
        codeEntry.SetBinding(Entry.TextProperty, nameof(ProductMeasurementViewModel.ProductCode));

        var nameEntry = new Entry { Placeholder = "Ürün Adı" };
        nameEntry.SetBinding(Entry.TextProperty, nameof(ProductMeasurementViewModel.ProductName));

        var eanEntry = new Entry { Placeholder = "EAN-13 (boş bırakılırsa 200-xxx otomatik üretilir)" };
        eanEntry.SetBinding(Entry.TextProperty, nameof(ProductMeasurementViewModel.Ean13));

        var widthEntry = MakeDecimalEntry("Genişlik (cm)", nameof(ProductMeasurementViewModel.Width));
        var lengthEntry = MakeDecimalEntry("Uzunluk (cm)", nameof(ProductMeasurementViewModel.Length));
        var heightEntry = MakeDecimalEntry("Yükseklik (cm)", nameof(ProductMeasurementViewModel.Height));
        var weightEntry = MakeDecimalEntry("Ağırlık (kg)", nameof(ProductMeasurementViewModel.WeightKg));

        var confLabel = new Label { FontSize = 12, TextColor = Color.FromArgb("#0F766E") };
        confLabel.SetBinding(Label.TextProperty, nameof(ProductMeasurementViewModel.MeasurementConfidenceText));

        var statusLabel = new Label { FontSize = 13, TextColor = Color.FromArgb("#1E293B") };
        statusLabel.SetBinding(Label.TextProperty, nameof(ProductMeasurementViewModel.StatusMessage));

        var saveBtn = new Button { Text = "Ürünü Kaydet ve Koli Önerisi Al", Command = _vm.SaveProductCommand, BackgroundColor = Color.FromArgb("#1D4ED8"), TextColor = Colors.White, FontAttributes = FontAttributes.Bold };

        var recList = new CollectionView
        {
            HeightRequest = 180,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { Padding = new Thickness(4, 6), FontSize = 13 };
                lbl.SetBinding(Label.TextProperty, nameof(Models.BinPackingRecommendationItemDto.SummaryLine));
                return lbl;
            })
        };
        recList.SetBinding(ItemsView.ItemsSourceProperty, nameof(ProductMeasurementViewModel.PackingRecommendations));

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = 16,
                Spacing = 10,
                Children =
                {
                    new Label { Text = "Modül 1 — 5x5 cm ArUco Ürün Ölçüm & Tanımlama", FontSize = 18, FontAttributes = FontAttributes.Bold },
                    new Label { Text = "Kural: Üst çekimde 5x5 cm ArUco kartını ürünün ÜST yüzeyiyle aynı düzleme yerleştiriniz.", FontSize = 12, TextColor = Colors.DarkSlateGray },
                    liveTopBtn, pickTopBtn, liveSideBtn, pickSideBtn, analyzeBtn,
                    confLabel,
                    new HorizontalStackLayout { Spacing = 8, Children = { liveScanBtn, serverScanBtn } },
                    codeEntry, nameEntry, eanEntry,
                    widthEntry, lengthEntry, heightEntry, weightEntry,
                    saveBtn, statusLabel, recList
                }
            }
        };
    }

    private static Entry MakeDecimalEntry(string placeholder, string propertyName)
    {
        var entry = new Entry { Placeholder = placeholder, Keyboard = Keyboard.Numeric };
        entry.SetBinding(Entry.TextProperty, propertyName, BindingMode.TwoWay, DecimalConv);
        SemanticProperties.SetDescription(entry, placeholder);
        return entry;
    }

    private async System.Threading.Tasks.Task CaptureLiveAsync(bool isTop)
    {
        try
        {
            var stage = isTop ? CameraCaptureStage.TopDownView : CameraCaptureStage.SideProfileView;
            var modal = new LiveCameraCapturePage(stage, _logger);
            await Navigation.PushModalAsync(modal);
            var img = await modal.WaitForResultAsync();
            if (img != null && img.IsSuccess)
                _vm.SetCapturedImage(isTop, img);
            else if (img?.ErrorMessage != null)
                _vm.StatusMessage = img.ErrorMessage;
        }
        catch (Exception ex)
        {
            _logger.Error("Canlı kamera açma hatası", ex);
            _vm.StatusMessage = $"Canlı kamera açılamadı ({ex.Message}); dosyadan seçimi deneyebilirsiniz.";
        }
    }

    private async System.Threading.Tasks.Task ScanBarcodeLiveAsync()
    {
        try
        {
            var modal = new LiveBarcodeScannerPage("Ürün EAN-13 Barkod Tarama");
            await Navigation.PushModalAsync(modal);
            var code = await modal.WaitForCodeAsync();
            if (!string.IsNullOrWhiteSpace(code))
            {
                _vm.Ean13 = code;
                _vm.StatusMessage = $"Cihaz içi barkod okundu: {code}";
            }
        }
        catch (Exception ex)
        {
            _logger.Error("Canlı barkod tarama hatası", ex);
            _vm.StatusMessage = $"Canlı tarayıcı açılamadı: {ex.Message}";
        }
    }
}
