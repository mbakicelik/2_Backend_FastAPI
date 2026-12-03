using System;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class BoxPackingPage : ContentPage, ITabActivatable
{
    private readonly BoxPackingViewModel _vm;
    private readonly IFileLoggerService _logger;

    public BoxPackingPage(BoxPackingViewModel viewModel, IFileLoggerService logger)
    {
        _vm = viewModel;
        _logger = logger;
        BindingContext = _vm;
        Title = "Paketleme";
        UiComponents.ApplyPageTheme(this);

        // --- Kart 1: Aktif Koli ---
        var boxTypePicker = new Picker { Title = "Koli tipi seçin...", ItemDisplayBinding = new Binding(nameof(Models.BoxTypeDto.DisplayTitle)) };
        boxTypePicker.SetBinding(Picker.ItemsSourceProperty, nameof(BoxPackingViewModel.AvailableBoxTypes));
        boxTypePicker.SetBinding(Picker.SelectedItemProperty, nameof(BoxPackingViewModel.SelectedBoxType));

        var startBoxBtn = UiComponents.StyledButton("Yeni Koli Başlat", UiComponents.BrandPrimary, height: 42, fontSize: 13);
        startBoxBtn.Command = _vm.StartNewBoxCommand;

        var liveQrBtn = UiComponents.StyledButton("Koli QR Tara", UiComponents.AccentBlue, height: 42, fontSize: 13);
        liveQrBtn.Clicked += async (_, _) => await ScanCodeLiveAsync(isBoxQr: true);

        var openBoxPicker = new Picker { Title = "Veya mevcut açık koli seçin...", ItemDisplayBinding = new Binding(nameof(Models.ExistingBoxSummaryDto.DisplaySummary)) };
        openBoxPicker.SetBinding(Picker.ItemsSourceProperty, nameof(BoxPackingViewModel.OpenBoxes));
        openBoxPicker.SetBinding(Picker.SelectedItemProperty, nameof(BoxPackingViewModel.SelectedExistingBox));

        var qrEntry = new Entry { Placeholder = "BOX-YYYYMMDD-XXXXX" };
        qrEntry.SetBinding(Entry.TextProperty, nameof(BoxPackingViewModel.ActiveBoxQrCode));

        var boxCard = UiComponents.Card(
            "1. Aktif Koli Seçimi",
            "Yeni fiziksel koli açabilir veya açık bir koliyi listeden/QR ile seçebilirsiniz.",
            UiComponents.LabeledField("Yeni Koli Tipi", boxTypePicker),
            UiComponents.TwoColGrid(startBoxBtn, liveQrBtn, spacing: 8),
            UiComponents.LabeledField("Mevcut Açık Koliler", openBoxPicker),
            UiComponents.LabeledField("Aktif Koli QR Kodu", qrEntry));

        // --- Kart 2: Ürün Ekleme ---
        var prodPicker = new Picker { Title = "Katalogdan ürün seçin...", ItemDisplayBinding = new Binding(nameof(Models.ProductSummaryDto.DisplayTitle)) };
        prodPicker.SetBinding(Picker.ItemsSourceProperty, nameof(BoxPackingViewModel.CatalogProducts));
        prodPicker.SetBinding(Picker.SelectedItemProperty, nameof(BoxPackingViewModel.SelectedCatalogProduct));

        var eanEntry = new Entry { Placeholder = "EAN-13 barkodu", Keyboard = Keyboard.Numeric };
        eanEntry.SetBinding(Entry.TextProperty, nameof(BoxPackingViewModel.ScannedProductEan13));

        var qtyEntry = new Entry { Placeholder = "1", Keyboard = Keyboard.Numeric };
        qtyEntry.SetBinding(Entry.TextProperty, nameof(BoxPackingViewModel.QuantityToPack));

        var liveEanBtn = UiComponents.OutlineButton("Barkod Tara", height: 42, fontSize: 13);
        liveEanBtn.Clicked += async (_, _) => await ScanCodeLiveAsync(isBoxQr: false);

        var addBtn = UiComponents.StyledButton("Koliye Ekle", UiComponents.Emerald, height: 44, fontSize: 13);
        addBtn.Command = _vm.AddProductToBoxCommand;

        var sealBtn = UiComponents.StyledButton("Koliyi Mühürle", UiComponents.Amber, height: 44, fontSize: 13);
        sealBtn.Command = _vm.SealActiveBoxCommand;

        var packCard = UiComponents.Card(
            "2. Ürün Paketleme",
            "3D sığma, %90 pratik hacim ve ağırlık limitleri otomatik doğrulanır.",
            UiComponents.LabeledField("Ürün Kataloğu", prodPicker),
            UiComponents.TwoColGrid(
                UiComponents.LabeledField("Ürün EAN-13", eanEntry),
                UiComponents.LabeledField("Adet", qtyEntry),
                spacing: 10),
            liveEanBtn,
            UiComponents.TwoColGrid(addBtn, sealBtn, spacing: 8));

        // --- Kart 3: Doluluk & İçerik ---
        var volLbl = new Label { Text = "Hacim Doluluğu", FontSize = 12, FontAttributes = FontAttributes.Bold };
        volLbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextMutedLight, UiComponents.TextMutedDark);

        var volBar = new ProgressBar { ProgressColor = UiComponents.AccentBlue, HeightRequest = 8 };
        volBar.SetBinding(ProgressBar.ProgressProperty, nameof(BoxPackingViewModel.VolumeProgress));

        var wtLbl = new Label { Text = "Ağırlık Doluluğu", FontSize = 12, FontAttributes = FontAttributes.Bold };
        wtLbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextMutedLight, UiComponents.TextMutedDark);

        var wtBar = new ProgressBar { ProgressColor = UiComponents.Amber, HeightRequest = 8 };
        wtBar.SetBinding(ProgressBar.ProgressProperty, nameof(BoxPackingViewModel.WeightProgress));

        var itemsList = new CollectionView
        {
            HeightRequest = 180,
            EmptyView = new Label
            {
                Text = "Seçili kolide henüz ürün yok.",
                FontSize = 12,
                TextColor = UiComponents.TextMutedLight,
                HorizontalTextAlignment = TextAlignment.Center,
                Margin = new Thickness(0, 16)
            },
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { FontSize = 13, LineBreakMode = LineBreakMode.WordWrap };
                lbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);
                lbl.SetBinding(Label.TextProperty, nameof(Models.BoxItemDetailDto.ItemSummaryLine));
                return UiComponents.ListItemCard(lbl);
            })
        };
        itemsList.SetBinding(ItemsView.ItemsSourceProperty, nameof(BoxPackingViewModel.CurrentBoxItems));

        var occupancyCard = UiComponents.Card(
            "3. Canlı Doluluk & Koli İçeriği",
            null,
            volLbl,
            volBar,
            wtLbl,
            wtBar,
            itemsList);

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = new Thickness(14, 12, 14, 24),
                Spacing = 12,
                Children =
                {
                    UiComponents.HeroHeader(
                        "3D BİN PACKİNG",
                        "Koli Paketleme & Adresleme",
                        "Açık kolilere ürün ekleyin, doluluk oranlarını anlık izleyin ve mühürleyin."),
                    UiComponents.StatusBanner(nameof(BoxPackingViewModel.StatusMessage), nameof(BoxPackingViewModel.IsBusy)),
                    boxCard,
                    packCard,
                    occupancyCard
                }
            }
        };
    }

    private async System.Threading.Tasks.Task ScanCodeLiveAsync(bool isBoxQr)
    {
        try
        {
            var (granted, permError) = await CameraMediaHelper.EnsureCameraPermissionAsync(_logger);
            if (!granted)
            {
                _vm.StatusMessage = permError ?? "Kamera izni gerekli.";
                await AppModalNav.DisplayAlertAsync("Kamera İzni", _vm.StatusMessage, "Tamam");
                return;
            }

            var mode = isBoxQr ? BarcodeScanMode.QrCode : BarcodeScanMode.Ean13;
            var modal = new LiveBarcodeScannerPage(isBoxQr ? "Koli QR Tara" : "Ürün EAN-13 Tara", mode);
            await AppModalNav.PushModalAsync(modal);
            var code = await modal.WaitForCodeAsync();
            if (!string.IsNullOrWhiteSpace(code))
            {
                if (isBoxQr)
                {
                    _vm.ActiveBoxQrCode = code;
                    await _vm.LoadExistingBoxByQrAsync();
                }
                else
                {
                    _vm.ScannedProductEan13 = code;
                    _vm.StatusMessage = $"Ürün barkodu okundu: {code}";
                }
            }
        }
        catch (Exception ex)
        {
            _logger.Error("Canlı tarayıcı hatası", ex);
            _vm.StatusMessage = $"Canlı tarayıcı açılamadı: {ex.Message}";
        }
    }

    public async System.Threading.Tasks.Task OnTabActivatedAsync()
    {
        try
        {
            await _vm.InitializeDataAsync();
        }
        catch (Exception ex)
        {
            _logger.Error("BoxPackingPage.OnTabActivated hatası", ex);
            _vm.StatusMessage = $"Koli ve ürün listesi yüklenemedi: {ex.Message}";
        }
    }

    protected override async void OnAppearing()
    {
        base.OnAppearing();
        await OnTabActivatedAsync();
    }
}
