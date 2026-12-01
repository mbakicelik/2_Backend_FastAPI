using System;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class BoxPackingPage : ContentPage
{
    private readonly BoxPackingViewModel _vm;
    private readonly IFileLoggerService _logger;

    public BoxPackingPage(BoxPackingViewModel viewModel, IFileLoggerService logger)
    {
        _vm = viewModel;
        _logger = logger;
        BindingContext = _vm;
        Title = "Paketleme";

        var boxTypePicker = new Picker { Title = "Yeni Koli İçin Tip Seçin", ItemDisplayBinding = new Binding(nameof(Models.BoxTypeDto.DisplayTitle)) };
        boxTypePicker.SetBinding(Picker.ItemsSourceProperty, nameof(BoxPackingViewModel.AvailableBoxTypes));
        boxTypePicker.SetBinding(Picker.SelectedItemProperty, nameof(BoxPackingViewModel.SelectedBoxType));

        var startBoxBtn = new Button { Text = "Yeni Fiziksel Koli Başlat", Command = _vm.StartNewBoxCommand, BackgroundColor = Color.FromArgb("#1E3A5F"), TextColor = Colors.White };

        var openBoxPicker = new Picker { Title = "Veya Mevcut Açık Koli Seçin", ItemDisplayBinding = new Binding(nameof(Models.ExistingBoxSummaryDto.DisplaySummary)) };
        openBoxPicker.SetBinding(Picker.ItemsSourceProperty, nameof(BoxPackingViewModel.OpenBoxes));
        openBoxPicker.SetBinding(Picker.SelectedItemProperty, nameof(BoxPackingViewModel.SelectedExistingBox));

        var qrEntry = new Entry { Placeholder = "Aktif Koli QR (BOX-YYYYMMDD-XXXXX)" };
        qrEntry.SetBinding(Entry.TextProperty, nameof(BoxPackingViewModel.ActiveBoxQrCode));

        var liveQrBtn = new Button { Text = "Canlı Koli QR Oku", BackgroundColor = Color.FromArgb("#2563EB"), TextColor = Colors.White };
        liveQrBtn.Clicked += async (_, _) => await ScanCodeLiveAsync(isBoxQr: true);

        var prodPicker = new Picker { Title = "Katalogdan Ürün Seç (opsiyonel)", ItemDisplayBinding = new Binding(nameof(Models.ProductSummaryDto.DisplayTitle)) };
        prodPicker.SetBinding(Picker.ItemsSourceProperty, nameof(BoxPackingViewModel.CatalogProducts));
        prodPicker.SetBinding(Picker.SelectedItemProperty, nameof(BoxPackingViewModel.SelectedCatalogProduct));

        var eanEntry = new Entry { Placeholder = "Ürün EAN-13 Barkodu" };
        eanEntry.SetBinding(Entry.TextProperty, nameof(BoxPackingViewModel.ScannedProductEan13));

        var liveEanBtn = new Button { Text = "Canlı Ürün Barkod Oku", BackgroundColor = Color.FromArgb("#2563EB"), TextColor = Colors.White };
        liveEanBtn.Clicked += async (_, _) => await ScanCodeLiveAsync(isBoxQr: false);

        var qtyEntry = new Entry { Placeholder = "Adet", Keyboard = Keyboard.Numeric };
        qtyEntry.SetBinding(Entry.TextProperty, nameof(BoxPackingViewModel.QuantityToPack));

        var addBtn = new Button { Text = "Ürünü Koliye Ekle", Command = _vm.AddProductToBoxCommand, BackgroundColor = Color.FromArgb("#047857"), TextColor = Colors.White, FontAttributes = FontAttributes.Bold };
        var sealBtn = new Button { Text = "Koliyi Mühürle", Command = _vm.SealActiveBoxCommand, BackgroundColor = Color.FromArgb("#B45309"), TextColor = Colors.White };

        var volBar = new ProgressBar { ProgressColor = Color.FromArgb("#2563EB") };
        volBar.SetBinding(ProgressBar.ProgressProperty, nameof(BoxPackingViewModel.VolumeProgress));

        var wtBar = new ProgressBar { ProgressColor = Color.FromArgb("#D97706") };
        wtBar.SetBinding(ProgressBar.ProgressProperty, nameof(BoxPackingViewModel.WeightProgress));

        var statusLbl = new Label { FontSize = 13 };
        statusLbl.SetBinding(Label.TextProperty, nameof(BoxPackingViewModel.StatusMessage));

        var itemsList = new CollectionView
        {
            HeightRequest = 180,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { Padding = new Thickness(4, 6), FontSize = 13 };
                lbl.SetBinding(Label.TextProperty, nameof(Models.BoxItemDetailDto.ItemSummaryLine));
                return lbl;
            })
        };
        itemsList.SetBinding(ItemsView.ItemsSourceProperty, nameof(BoxPackingViewModel.CurrentBoxItems));

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = 16,
                Spacing = 10,
                Children =
                {
                    new Label { Text = "Modül 3 — Koli Paketleme & Adresleme", FontSize = 18, FontAttributes = FontAttributes.Bold },
                    boxTypePicker, startBoxBtn, openBoxPicker,
                    qrEntry, liveQrBtn,
                    prodPicker, eanEntry, liveEanBtn, qtyEntry,
                    new HorizontalStackLayout { Spacing = 8, Children = { addBtn, sealBtn } },
                    new Label { Text = "Hacim Doluluğu" }, volBar,
                    new Label { Text = "Ağırlık Doluluğu" }, wtBar,
                    statusLbl, itemsList
                }
            }
        };
    }

    private async System.Threading.Tasks.Task ScanCodeLiveAsync(bool isBoxQr)
    {
        try
        {
            var modal = new LiveBarcodeScannerPage(isBoxQr ? "Koli QR Tara" : "Ürün EAN-13 Tara");
            await Navigation.PushModalAsync(modal);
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

    protected override async void OnAppearing()
    {
        base.OnAppearing();
        try
        {
            await _vm.InitializeDataAsync();
        }
        catch (Exception ex)
        {
            _logger.Error("BoxPackingPage.OnAppearing hatası", ex);
            _vm.StatusMessage = $"Koli ve ürün listesi yüklenemedi: {ex.Message}";
        }
    }
}
