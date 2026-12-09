using System;
using Microsoft.Maui.Controls;
using SmartWarehouse.Client.Converters;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class BoxTypeManagementPage : ContentPage, ITabActivatable
{
    private readonly BoxTypeManagementViewModel _vm;
    private readonly IWarehouseApiService _apiService;
    private readonly IFileLoggerService _logger;
    private static readonly TurkishDecimalConverter DecimalConv = new();
    private bool _isMeasuring;

    public BoxTypeManagementPage(BoxTypeManagementViewModel viewModel, IWarehouseApiService apiService, IFileLoggerService logger)
    {
        _vm = viewModel;
        _apiService = apiService;
        _logger = logger;
        BindingContext = _vm;
        Title = "Koli Tipleri";
        UiComponents.ApplyPageTheme(this);

        var codeEntry = new Entry { Placeholder = "Örn. KOLI-M-01" };
        codeEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.TypeCode));

        var nameEntry = new Entry { Placeholder = "Örn. Orta Boy Lojistik Koli" };
        nameEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.TypeName));

        var wEntry = new Entry { Placeholder = "0.0", Keyboard = Keyboard.Numeric };
        wEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.Width), BindingMode.TwoWay, DecimalConv);

        var lEntry = new Entry { Placeholder = "0.0", Keyboard = Keyboard.Numeric };
        lEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.Length), BindingMode.TwoWay, DecimalConv);

        var hEntry = new Entry { Placeholder = "0.0", Keyboard = Keyboard.Numeric };
        hEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.Height), BindingMode.TwoWay, DecimalConv);

        var wtEntry = new Entry { Placeholder = "Opsiyonel", Keyboard = Keyboard.Numeric };
        wtEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.MaxWeightCapacityKg), BindingMode.TwoWay, DecimalConv);

        var measureBtn = UiComponents.OutlineButton("Kamera ile Ölç", height: 44, fontSize: 13);
        measureBtn.Clicked += async (_, _) => await MeasureBoxInAppAsync();

        var saveBtn = UiComponents.StyledButton("Koli Tipini Kaydet", UiComponents.BrandPrimary, height: 44, fontSize: 13);
        saveBtn.Command = _vm.SaveBoxTypeCommand;

        var formCard = UiComponents.Card(
            "Yeni Koli Tipi Tanımla",
            "İç ölçüleri cm, maksimum taşıma kapasitesini kg cinsinden girin.",
            UiComponents.TwoColGrid(
                UiComponents.LabeledField("Koli Kodu", codeEntry),
                UiComponents.LabeledField("Koli Adı", nameEntry),
                spacing: 10),
            UiComponents.TwoColGrid(
                UiComponents.LabeledField("Genişlik (cm)", wEntry),
                UiComponents.LabeledField("Uzunluk (cm)", lEntry),
                spacing: 10),
            UiComponents.TwoColGrid(
                UiComponents.LabeledField("Yükseklik (cm)", hEntry),
                UiComponents.LabeledField("Maks. Ağırlık (kg)", wtEntry),
                spacing: 10),
            UiComponents.TwoColGrid(measureBtn, saveBtn, spacing: 8));

        var list = new CollectionView
        {
            HeightRequest = 240,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { FontSize = 13, LineBreakMode = LineBreakMode.WordWrap };
                lbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);
                lbl.SetBinding(Label.TextProperty, nameof(Models.BoxTypeDto.DisplayTitle));
                return UiComponents.ListItemCard(lbl);
            })
        };
        list.SetBinding(ItemsView.ItemsSourceProperty, nameof(BoxTypeManagementViewModel.ActiveBoxTypes));

        var listCard = UiComponents.Card("Aktif Koli Tipleri", null, list);

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = new Thickness(14, 12, 14, 24),
                Spacing = 12,
                Children =
                {
                    UiComponents.HeroHeader(
                        "KOLİ KATALOĞU",
                        "Koli Tipleri Yönetimi",
                        "Standart sevkiyat kolilerinin iç boyutlarını ve ağırlık sınırlarını yönetin."),
                    UiComponents.StatusBanner(nameof(BoxTypeManagementViewModel.StatusMessage), nameof(BoxTypeManagementViewModel.IsBusy)),
                    formCard,
                    listCard
                }
            }
        };
    }

    private async System.Threading.Tasks.Task MeasureBoxInAppAsync()
    {
        if (_isMeasuring) return;
        _isMeasuring = true;
        try
        {
            var (granted, permError) = await CameraMediaHelper.EnsureCameraPermissionAsync(_logger);
            if (!granted)
            {
                _vm.StatusMessage = permError ?? "Kamera izni verilmedi.";
                await AppModalNav.DisplayAlertAsync("Kamera İzni Gerekli", _vm.StatusMessage, "Tamam");
                return;
            }

            _vm.StatusMessage = "1/2 — Koli üst görseli için kamera açılıyor...";
            var topModal = new LiveCameraCapturePage(CameraCaptureStage.TopDownView, _apiService, _logger);
            await AppModalNav.PushModalAsync(topModal);
            var top = await topModal.WaitForResultAsync();
            if (top != null && top.RequestSystemCameraFallback)
                top = await CameraMediaHelper.CaptureFromCameraAsync("Koli Üst Görsel", _logger);
            if (top == null || !top.IsSuccess) return;

            // Android CameraX'in ilk oturumu tamamen serbest bırakması ve modal geçişinin bitmesi için kısa bekleme
            _vm.StatusMessage = "1. Üst görsel alındı — 2/2 Yan profil kamerası hazırlanıyor...";
            await System.Threading.Tasks.Task.Delay(450);

            double? exp1 = top.EstimatedPrimaryCm is >= 1.5 ? top.EstimatedPrimaryCm : null;
            double? exp2 = top.EstimatedSecondaryCm is >= 1.5 ? top.EstimatedSecondaryCm : null;

            var sideModal = new LiveCameraCapturePage(CameraCaptureStage.SideProfileView, _apiService, _logger, exp1, exp2);
            await AppModalNav.PushModalAsync(sideModal);
            var side = await sideModal.WaitForResultAsync();
            if (side != null && side.RequestSystemCameraFallback)
                side = await CameraMediaHelper.CaptureFromCameraAsync("Koli Yan Görsel", _logger);
            if (side == null || !side.IsSuccess) return;

            await _vm.MeasureBoxFromImagesAsync(top, side);
        }
        catch (Exception ex)
        {
            _logger.Error("Uygulama içi koli ölçüm hatası", ex);
            _vm.StatusMessage = $"Ölçüm tamamlanamadı: {ex.Message}";
        }
        finally
        {
            _isMeasuring = false;
        }
    }

    public async System.Threading.Tasks.Task OnTabActivatedAsync()
    {
        try
        {
            await _vm.LoadBoxTypesAsync();
        }
        catch (Exception ex)
        {
            _logger.Error("BoxTypeManagementPage.OnTabActivated hatası", ex);
            _vm.StatusMessage = $"Koli tipleri yüklenemedi: {ex.Message}";
        }
    }

    protected override async void OnAppearing()
    {
        base.OnAppearing();
        if (_isMeasuring) return;
        await OnTabActivatedAsync();
    }
}
