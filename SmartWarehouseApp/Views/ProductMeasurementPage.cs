using System;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Converters;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class ProductMeasurementPage : ContentPage
{
    private readonly ProductMeasurementViewModel _vm;
    private readonly IWarehouseApiService _apiService;
    private readonly IFileLoggerService _logger;
    private static readonly TurkishDecimalConverter DecimalConv = new();
    private double? _lastTopLivePrimaryCm;
    private double? _lastTopLiveSecondaryCm;

    public ProductMeasurementPage(ProductMeasurementViewModel viewModel, IWarehouseApiService apiService, IFileLoggerService logger)
    {
        _vm = viewModel;
        _apiService = apiService;
        _logger = logger;
        BindingContext = _vm;
        Title = "Ürün Ölçüm";
        UiComponents.ApplyPageTheme(this);

        // --- Üst & Yan Görsel Çekim Kartları (2 Sütunlu Responsive Grid) ---
        var topSlot = BuildPhotoCaptureTile(
            title: "1. Üst Görsel",
            badgeBinding: nameof(ProductMeasurementViewModel.TopCaptureBadge),
            imageBinding: nameof(ProductMeasurementViewModel.TopImagePreview),
            onCamera: async () => await CaptureLiveAsync(isTop: true),
            pickCommand: _vm.PickTopFileCommand);

        var sideSlot = BuildPhotoCaptureTile(
            title: "2. Yan Profil",
            badgeBinding: nameof(ProductMeasurementViewModel.SideCaptureBadge),
            imageBinding: nameof(ProductMeasurementViewModel.SideImagePreview),
            onCamera: async () => await CaptureLiveAsync(isTop: false),
            pickCommand: _vm.PickSideFileCommand);

        var analyzeBtn = UiComponents.StyledButton("5×5 ArUco ile Boyutları Hesapla", UiComponents.Emerald, height: 48, fontSize: 14);
        analyzeBtn.Command = _vm.AnalyzeDualImagesCommand;

        var captureCard = UiComponents.Card(
            "Adım 1 — Çift Açılı Fotoğraf Çekimi",
            "En iyi doğruluk için 5×5 cm ArUco kartını 7×7 cm kesip kullanın. Üst çekimde kart ürünün üst yüzeyiyle aynı yükseklikte olmalı.",
            UiComponents.TwoColGrid(topSlot, sideSlot, spacing: 10),
            analyzeBtn);

        // --- Ölçüm Doğrulama Önizlemesi (Backend yeşil kutulu görselleri) ---
        var topVerifiedImg = new Image { Aspect = Aspect.AspectFit, HeightRequest = 140 };
        topVerifiedImg.SetBinding(Image.SourceProperty, nameof(ProductMeasurementViewModel.TopVerifiedPreview));

        var sideVerifiedImg = new Image { Aspect = Aspect.AspectFit, HeightRequest = 140 };
        sideVerifiedImg.SetBinding(Image.SourceProperty, nameof(ProductMeasurementViewModel.SideVerifiedPreview));

        var verifiedGrid = UiComponents.TwoColGrid(
            WrapPreviewBox("Üst Tespit", topVerifiedImg, () => OpenBoxAdjustAsync(isTop: true)),
            WrapPreviewBox("Yan Tespit", sideVerifiedImg, () => OpenBoxAdjustAsync(isTop: false)),
            spacing: 8);

        var adjustTopBtn = UiComponents.OutlineButton("Üst Kutuyu Düzelt", height: 38, fontSize: 12);
        adjustTopBtn.Clicked += async (_, _) => await OpenBoxAdjustAsync(isTop: true);

        var adjustSideBtn = UiComponents.OutlineButton("Yan Yükseklik / Kumpas", height: 38, fontSize: 12);
        adjustSideBtn.Clicked += async (_, _) => await OpenBoxAdjustAsync(isTop: false);

        var confLabel = new Label
        {
            FontSize = 12,
            FontAttributes = FontAttributes.Bold,
            TextColor = UiComponents.Emerald,
            LineBreakMode = LineBreakMode.WordWrap
        };
        confLabel.SetBinding(Label.TextProperty, nameof(ProductMeasurementViewModel.MeasurementConfidenceText));
        confLabel.SetBinding(VisualElement.IsVisibleProperty, nameof(ProductMeasurementViewModel.HasConfidenceText));

        var verificationCard = UiComponents.Card(
            "Ölçüm Doğrulama (Mavi: ArUco • Yeşil: Ürün)",
            "Yeşil kutu yanlış yeri seçtiyse 'Kutuyu Düzelt' veya 'Yan Yükseklik / Kumpas' ile 1 saniyede düzeltebilirsiniz.",
            verifiedGrid,
            UiComponents.TwoColGrid(adjustTopBtn, adjustSideBtn, spacing: 8),
            confLabel);
        verificationCard.SetBinding(VisualElement.IsVisibleProperty, nameof(ProductMeasurementViewModel.HasVerifiedPreviews));
        verificationCard.PropertyChanged += async (_, args) =>
        {
            if (args.PropertyName == nameof(VisualElement.IsVisible) && verificationCard.IsVisible)
            {
                await UiComponents.AnimateEntranceAsync(verificationCard);
                await UiComponents.AnimatePulseAsync(verificationCard, withHaptic: true);
            }
        };

        // --- Adım 2: Ölçülen Boyutlar (2x2 Etiketli Grid) & Hacim Özeti ---
        var widthEntry = MakeDecimalEntry("0.0", nameof(ProductMeasurementViewModel.Width));
        var lengthEntry = MakeDecimalEntry("0.0", nameof(ProductMeasurementViewModel.Length));
        var heightEntry = MakeDecimalEntry("0.0", nameof(ProductMeasurementViewModel.Height));
        var weightEntry = MakeDecimalEntry("Opsiyonel", nameof(ProductMeasurementViewModel.WeightKg));

        var dimRow1 = UiComponents.TwoColGrid(
            UiComponents.LabeledField("Genişlik (cm)", widthEntry),
            UiComponents.LabeledField("Uzunluk (cm)", lengthEntry),
            spacing: 10);

        var dimRow2 = UiComponents.TwoColGrid(
            UiComponents.LabeledField("Yükseklik (cm)", heightEntry),
            UiComponents.LabeledField("Ağırlık (kg)", weightEntry),
            spacing: 10);

        var volValLabel = new Label
        {
            FontSize = 17,
            FontAttributes = FontAttributes.Bold,
            TextColor = UiComponents.AccentBlue,
            HorizontalTextAlignment = TextAlignment.End,
            VerticalOptions = LayoutOptions.Center
        };
        volValLabel.SetBinding(Label.TextProperty, nameof(ProductMeasurementViewModel.VolumeDisplayText));

        var volCaption = new Label
        {
            Text = "Hesaplanan Hacim",
            FontSize = 13,
            FontAttributes = FontAttributes.Bold,
            VerticalOptions = LayoutOptions.Center
        };
        volCaption.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextMutedLight, UiComponents.TextMutedDark);

        var volGrid = new Grid
        {
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(GridLength.Auto)
            }
        };
        volGrid.Add(volCaption, 0, 0);
        volGrid.Add(volValLabel, 1, 0);

        var volBar = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 10 },
            Padding = new Thickness(12, 10),
            Content = volGrid
        };
        volBar.SetAppThemeColor(VisualElement.BackgroundColorProperty, UiComponents.InputBgLight, UiComponents.InputBgDark);
        volBar.SetAppThemeColor(Border.StrokeProperty, UiComponents.StrokeLight, UiComponents.StrokeDark);

        var dimsCard = UiComponents.Card(
            "Adım 2 — Ölçülen Boyutlar",
            "Gerekirse değerleri elle düzeltebilirsiniz; hacim otomatik güncellenir.",
            dimRow1,
            dimRow2,
            volBar);

        // --- Adım 3: Ürün Kimliği & Barkod (Etiket/Ad Tabanlı Otomatik Ürün Kodu) ---
        var liveScanBtn = UiComponents.StyledButton("Etiket / Barkod Tara", UiComponents.AccentBlue, height: 42, fontSize: 13);
        liveScanBtn.Clicked += async (_, _) => await ScanBarcodeLiveAsync();

        var serverScanBtn = UiComponents.OutlineButton("Galeriden Oku", height: 42, fontSize: 13);
        serverScanBtn.Command = _vm.ScanBarcodeViaCameraCommand;

        var eanEntry = new Entry { Placeholder = "Boş bırakılırsa 200-xxx üretilir", Keyboard = Keyboard.Numeric };
        eanEntry.SetBinding(Entry.TextProperty, nameof(ProductMeasurementViewModel.Ean13));

        var nameEntry = new Entry { Placeholder = "Örn. Sensör Kutusu 24V" };
        nameEntry.SetBinding(Entry.TextProperty, nameof(ProductMeasurementViewModel.ProductName));

        var codeEntry = new Entry { Placeholder = "Otomatik üretilir (veya elle girin)" };
        codeEntry.SetBinding(Entry.TextProperty, nameof(ProductMeasurementViewModel.ProductCode));

        var autoCodeBtn = UiComponents.OutlineButton("Üret", height: 46, fontSize: 12);
        autoCodeBtn.WidthRequest = 68;
        autoCodeBtn.VerticalOptions = LayoutOptions.End;
        autoCodeBtn.Command = _vm.RegenerateProductCodeCommand;

        var codeRow = new Grid
        {
            ColumnSpacing = 8,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(GridLength.Auto)
            }
        };
        codeRow.Add(UiComponents.LabeledField("Ürün Kodu (Otomatik)", codeEntry), 0, 0);
        codeRow.Add(autoCodeBtn, 1, 0);

        var codeHintLbl = new Label
        {
            FontSize = 11,
            TextColor = UiComponents.AccentBlue,
            LineBreakMode = LineBreakMode.WordWrap
        };
        codeHintLbl.SetBinding(Label.TextProperty, nameof(ProductMeasurementViewModel.ProductCodeHintText));

        var saveBtn = UiComponents.StyledButton("Ürünü Kaydet & Koli Önerisi Al", UiComponents.BrandPrimary, height: 48, fontSize: 14);
        saveBtn.Command = _vm.SaveProductCommand;

        var productCard = UiComponents.Card(
            "Adım 3 — Ürün Bilgileri & Barkod",
            "Etikette barkod/QR varsa Ürün Kodu otomatik dolar; yoksa Ürün Adı girildiğinde otomatik oluşturulur.",
            UiComponents.TwoColGrid(liveScanBtn, serverScanBtn, spacing: 8),
            UiComponents.LabeledField("EAN-13 Barkod", eanEntry),
            UiComponents.LabeledField("Ürün Adı", nameEntry),
            codeRow,
            codeHintLbl,
            saveBtn);

        // --- Koli Önerileri ---
        var recList = new CollectionView
        {
            HeightRequest = 160,
            EmptyView = new Label
            {
                Text = "Ürün kaydedildiğinde 3D Bin Packing koli önerileri burada listelenir.",
                FontSize = 12,
                TextColor = UiComponents.TextMutedLight,
                HorizontalTextAlignment = TextAlignment.Center,
                VerticalTextAlignment = TextAlignment.Center,
                Margin = new Thickness(8, 16)
            },
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { FontSize = 13, LineBreakMode = LineBreakMode.WordWrap };
                lbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);
                lbl.SetBinding(Label.TextProperty, nameof(Models.BinPackingRecommendationItemDto.SummaryLine));
                return UiComponents.ListItemCard(lbl);
            })
        };
        recList.SetBinding(ItemsView.ItemsSourceProperty, nameof(ProductMeasurementViewModel.PackingRecommendations));

        var recCard = UiComponents.Card("3D Koli Önerileri", null, recList);

        var statusBanner = UiComponents.StatusBanner(
            nameof(ProductMeasurementViewModel.StatusMessage),
            nameof(ProductMeasurementViewModel.IsBusy));

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = new Thickness(14, 12, 14, 24),
                Spacing = 12,
                Children =
                {
                    UiComponents.HeroHeader(
                        "5×5 CM ARUCO ÖLÇÜM MOTORU",
                        "Ürün Hacim Ölçüm & Kayıt",
                        "Üst ve yan fotoğraf çekin, yeşil doğrulama kutusunu kontrol edip kaydedin."),
                    statusBanner,
                    captureCard,
                    verificationCard,
                    dimsCard,
                    productCard,
                    recCard
                }
            }
        };
    }

    private static Border BuildPhotoCaptureTile(
        string title,
        string badgeBinding,
        string imageBinding,
        Func<System.Threading.Tasks.Task> onCamera,
        System.Windows.Input.ICommand pickCommand)
    {
        var titleLbl = new Label { Text = title, FontSize = 13, FontAttributes = FontAttributes.Bold };
        titleLbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);

        var badgeLbl = new Label { FontSize = 11, FontAttributes = FontAttributes.Bold, TextColor = UiComponents.Emerald };
        badgeLbl.SetBinding(Label.TextProperty, badgeBinding);

        var previewImg = new Image { Aspect = Aspect.AspectFill, HeightRequest = 96 };
        previewImg.SetBinding(Image.SourceProperty, imageBinding);

        var previewHolder = new Border
        {
            HeightRequest = 96,
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 10 },
            Content = previewImg
        };
        previewHolder.SetAppThemeColor(VisualElement.BackgroundColorProperty, UiComponents.PageBgLight, UiComponents.Navy);
        previewHolder.SetAppThemeColor(Border.StrokeProperty, UiComponents.StrokeLight, UiComponents.StrokeDark);

        var camBtn = UiComponents.StyledButton("Kamera", UiComponents.BrandPrimary, height: 38, fontSize: 12);
        camBtn.Clicked += async (_, _) => await onCamera();

        var pickBtn = UiComponents.OutlineButton("Galeri", height: 36, fontSize: 12);
        pickBtn.Command = pickCommand;

        var tile = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 12 },
            Padding = new Thickness(10),
            Content = new VerticalStackLayout
            {
                Spacing = 6,
                Children = { titleLbl, badgeLbl, previewHolder, camBtn, pickBtn }
            }
        };
        tile.SetAppThemeColor(VisualElement.BackgroundColorProperty, UiComponents.InputBgLight, UiComponents.InputBgDark);
        tile.SetAppThemeColor(Border.StrokeProperty, UiComponents.StrokeLight, UiComponents.StrokeDark);
        return tile;
    }

    private static Border WrapPreviewBox(string caption, Image img, Func<System.Threading.Tasks.Task>? onTap = null)
    {
        var lbl = new Label { Text = caption, FontSize = 11, FontAttributes = FontAttributes.Bold, HorizontalTextAlignment = TextAlignment.Center };
        lbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextMutedLight, UiComponents.TextMutedDark);

        var box = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 10 },
            Padding = new Thickness(6),
            Content = new VerticalStackLayout { Spacing = 4, Children = { lbl, img } }
        };
        box.SetAppThemeColor(VisualElement.BackgroundColorProperty, UiComponents.InputBgLight, UiComponents.InputBgDark);
        box.SetAppThemeColor(Border.StrokeProperty, UiComponents.StrokeLight, UiComponents.StrokeDark);

        if (onTap != null)
        {
            var tap = new TapGestureRecognizer();
            tap.Tapped += async (_, _) => await onTap();
            box.GestureRecognizers.Add(tap);
        }
        return box;
    }

    private async System.Threading.Tasks.Task OpenBoxAdjustAsync(bool isTop)
    {
        try
        {
            var bytes = isTop ? _vm.LastTopRectifiedBytes : _vm.LastSideRectifiedBytes;
            var rw = isTop ? _vm.LastTopRectifiedWidthPx : _vm.LastSideRectifiedWidthPx;
            var rh = isTop ? _vm.LastTopRectifiedHeightPx : _vm.LastSideRectifiedHeightPx;
            var ppm = isTop ? _vm.LastPpmTop : _vm.LastPpmSide;
            var quadNorm = isTop ? _vm.LastTopQuadNorm : _vm.LastSideQuadNorm;
            var altQuads = isTop ? _vm.LastTopAltQuadsNorm : _vm.LastSideAltQuadsNorm;

            if (bytes == null || rw <= 0 || rh <= 0 || ppm <= 0)
            {
                _vm.StatusMessage = "Önce 'Boyutları Hesapla' ile ArUco kalibrasyonunu tamamlayın.";
                return;
            }

            var modal = new MeasurementBoxAdjustPage(isTop, bytes, rw, rh, ppm, quadNorm, altQuads);
            await AppModalNav.PushModalAsync(modal);
            var adjusted = await modal.WaitForResultAsync();
            if (adjusted != null)
                _vm.ApplyManualBoxAdjustment(isTop, adjusted);
        }
        catch (Exception ex)
        {
            _logger.Error("Kutu düzenleme açma hatası", ex);
            _vm.StatusMessage = $"Kutu düzenleyici açılamadı: {ex.Message}";
        }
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
            var (granted, permError) = await CameraMediaHelper.EnsureCameraPermissionAsync(_logger);
            if (!granted)
            {
                _vm.StatusMessage = permError ?? "Kamera izni verilmedi.";
                await AppModalNav.DisplayAlertAsync("Kamera İzni Gerekli", _vm.StatusMessage, "Tamam");
                return;
            }

            var stage = isTop ? CameraCaptureStage.TopDownView : CameraCaptureStage.SideProfileView;
            double? exp1 = null;
            double? exp2 = null;
            if (!isTop)
            {
                if (_lastTopLivePrimaryCm is >= 1.5 && _lastTopLiveSecondaryCm is >= 1.5)
                {
                    exp1 = _lastTopLivePrimaryCm;
                    exp2 = _lastTopLiveSecondaryCm;
                }
                else if (_vm.Width >= 1.5m && _vm.Length >= 1.5m)
                {
                    exp1 = (double)_vm.Width;
                    exp2 = (double)_vm.Length;
                }
            }

            var modal = new LiveCameraCapturePage(stage, _apiService, _logger, exp1, exp2);
            await AppModalNav.PushModalAsync(modal);
            var img = await modal.WaitForResultAsync();

            if (img != null && img.RequestSystemCameraFallback)
            {
                var title = isTop ? "Üst Görsel Çekimi" : "Yan Profil Çekimi";
                img = await CameraMediaHelper.CaptureFromCameraAsync(title, _logger);
            }

            if (img != null && img.IsSuccess)
            {
                if (isTop && img.EstimatedPrimaryCm is >= 1.5 && img.EstimatedSecondaryCm is >= 1.5)
                {
                    _lastTopLivePrimaryCm = img.EstimatedPrimaryCm;
                    _lastTopLiveSecondaryCm = img.EstimatedSecondaryCm;
                }
                _vm.SetCapturedImage(isTop, img);
            }
            else if (img?.ErrorMessage != null)
                _vm.StatusMessage = img.ErrorMessage;
        }
        catch (Exception ex)
        {
            _logger.Error("Canlı kamera açma hatası", ex);
            _vm.StatusMessage = $"Canlı kamera açılamadı ({ex.Message}); sistem kamerası deneniyor...";
            var fallback = await CameraMediaHelper.CaptureFromCameraAsync(
                isTop ? "Üst Görsel Çekimi" : "Yan Profil Çekimi", _logger);
            if (fallback.IsSuccess)
                _vm.SetCapturedImage(isTop, fallback);
        }
    }

    private async System.Threading.Tasks.Task ScanBarcodeLiveAsync()
    {
        try
        {
            var (granted, permError) = await CameraMediaHelper.EnsureCameraPermissionAsync(_logger);
            if (!granted)
            {
                _vm.StatusMessage = permError ?? "Kamera izni verilmedi.";
                await AppModalNav.DisplayAlertAsync("Kamera İzni Gerekli", _vm.StatusMessage, "Tamam");
                return;
            }

            var modal = new LiveBarcodeScannerPage("Ürün Etiket / Barkod Tarama", BarcodeScanMode.ProductLabel);
            await AppModalNav.PushModalAsync(modal);
            var code = await modal.WaitForCodeAsync();
            if (!string.IsNullOrWhiteSpace(code))
            {
                _vm.ApplyScannedLabelCode(code, "canlı tarayıcı");
            }
        }
        catch (Exception ex)
        {
            _logger.Error("Canlı barkod tarama hatası", ex);
            _vm.StatusMessage = $"Canlı tarayıcı açılamadı: {ex.Message}";
        }
    }
}
