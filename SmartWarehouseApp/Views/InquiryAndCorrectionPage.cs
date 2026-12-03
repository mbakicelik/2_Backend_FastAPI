using System;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class InquiryAndCorrectionPage : ContentPage
{
    private readonly InquiryAndCorrectionViewModel _vm;

    public InquiryAndCorrectionPage(InquiryAndCorrectionViewModel viewModel)
    {
        _vm = viewModel;
        BindingContext = viewModel;
        Title = "Sorgula";
        UiComponents.ApplyPageTheme(this);

        // --- Kart 1: Ürün Sorgulama ---
        var prodEntry = new Entry { Placeholder = "EAN-13 barkodunu girin", Keyboard = Keyboard.Numeric };
        prodEntry.SetBinding(Entry.TextProperty, nameof(InquiryAndCorrectionViewModel.QueryProductEan13));

        var prodScanBtn = UiComponents.StyledButton("EAN-13 Tara", UiComponents.AccentBlue, height: 42, fontSize: 13);
        prodScanBtn.Clicked += async (_, _) => await ScanAndSearchAsync(isBoxQr: false);

        var prodSearchBtn = UiComponents.StyledButton("Ürünü Sorgula", UiComponents.BrandPrimary, height: 42, fontSize: 13);
        prodSearchBtn.Command = viewModel.SearchProductCommand;

        var prodSummary = new Label { FontSize = 13, FontAttributes = FontAttributes.Bold, LineBreakMode = LineBreakMode.WordWrap };
        prodSummary.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);
        prodSummary.SetBinding(Label.TextProperty, nameof(InquiryAndCorrectionViewModel.ProductSummaryText));

        var locList = new CollectionView
        {
            HeightRequest = 130,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { FontSize = 13, LineBreakMode = LineBreakMode.WordWrap };
                lbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);
                lbl.SetBinding(Label.TextProperty, nameof(Models.ProductBoxLocationDto.LocationLine));
                return UiComponents.ListItemCard(lbl);
            })
        };
        locList.SetBinding(ItemsView.ItemsSourceProperty, nameof(InquiryAndCorrectionViewModel.ProductLocations));

        var productCard = UiComponents.Card(
            "Ürün Konum Sorgulama",
            "Ürünün boyutlarını ve hangi kolilerde bulunduğunu anında görün.",
            UiComponents.LabeledField("Ürün EAN-13 Barkodu", prodEntry),
            UiComponents.TwoColGrid(prodScanBtn, prodSearchBtn, spacing: 8),
            prodSummary,
            locList);

        // --- Kart 2: Koli Sorgulama & Sevk ---
        var boxEntry = new Entry { Placeholder = "BOX-YYYYMMDD-XXXXX" };
        boxEntry.SetBinding(Entry.TextProperty, nameof(InquiryAndCorrectionViewModel.QueryBoxQrCode));

        var boxScanBtn = UiComponents.StyledButton("Koli QR Tara", UiComponents.Emerald, height: 42, fontSize: 13);
        boxScanBtn.Clicked += async (_, _) => await ScanAndSearchAsync(isBoxQr: true);

        var boxSearchBtn = UiComponents.StyledButton("Koliyi Sorgula", UiComponents.BrandPrimary, height: 42, fontSize: 13);
        boxSearchBtn.Command = viewModel.SearchBoxCommand;

        var shipBtn = UiComponents.StyledButton("Mühürlü Koliyi Sevk Et", UiComponents.AccentBlue, height: 42, fontSize: 13);
        shipBtn.Command = viewModel.ShipBoxCommand;

        var boxSummary = new Label { FontSize = 13, FontAttributes = FontAttributes.Bold, LineBreakMode = LineBreakMode.WordWrap };
        boxSummary.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);
        boxSummary.SetBinding(Label.TextProperty, nameof(InquiryAndCorrectionViewModel.BoxSummaryText));

        var boxItemsList = new CollectionView
        {
            HeightRequest = 220,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label
                {
                    VerticalOptions = LayoutOptions.Center,
                    FontSize = 13,
                    LineBreakMode = LineBreakMode.WordWrap
                };
                lbl.SetAppThemeColor(Label.TextColorProperty, UiComponents.TextPrimaryLight, UiComponents.TextPrimaryDark);
                lbl.SetBinding(Label.TextProperty, nameof(Models.BoxItemDetailDto.ItemSummaryLine));

                var minusBtn = UiComponents.OutlineButton("-1", height: 36, fontSize: 12);
                minusBtn.WidthRequest = 48;
                minusBtn.Command = viewModel.RemoveOneUnitCommand;
                minusBtn.SetBinding(Button.CommandParameterProperty, ".");

                var delBtn = UiComponents.StyledButton("Sil", UiComponents.DangerRed, height: 36, fontSize: 12);
                delBtn.WidthRequest = 56;
                delBtn.Command = viewModel.RemoveAllUnitsCommand;
                delBtn.SetBinding(Button.CommandParameterProperty, ".");

                // 3 sütunlu responsive Grid: uzun metin -1 ve Sil butonlarını asla dışarı itmez
                var row = new Grid
                {
                    ColumnSpacing = 6,
                    ColumnDefinitions =
                    {
                        new ColumnDefinition(GridLength.Star),
                        new ColumnDefinition(GridLength.Auto),
                        new ColumnDefinition(GridLength.Auto)
                    }
                };
                row.Add(lbl, 0, 0);
                row.Add(minusBtn, 1, 0);
                row.Add(delBtn, 2, 0);

                return UiComponents.ListItemCard(row);
            })
        };
        boxItemsList.SetBinding(ItemsView.ItemsSourceProperty, nameof(InquiryAndCorrectionViewModel.QueriedBoxItems));

        var boxCard = UiComponents.Card(
            "Koli İçeriği, Düzeltme & Sevk",
            "Açık kolilerden ürün eksiltebilir/silebilir, mühürlü kolileri sevk edebilirsiniz.",
            UiComponents.LabeledField("Koli QR Kodu", boxEntry),
            UiComponents.TwoColGrid(boxScanBtn, boxSearchBtn, spacing: 8),
            shipBtn,
            boxSummary,
            boxItemsList);

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = new Thickness(14, 12, 14, 24),
                Spacing = 12,
                Children =
                {
                    UiComponents.HeroHeader(
                        "TAKİP & SEVKİYAT",
                        "Sorgulama, Düzeltme & Sevk",
                        "Ürün ve koli kayıtlarını inceleyin, açık kolilerde içerik güncelleyin."),
                    UiComponents.StatusBanner(nameof(InquiryAndCorrectionViewModel.StatusMessage), nameof(InquiryAndCorrectionViewModel.IsBusy)),
                    productCard,
                    boxCard
                }
            }
        };
    }

    private async System.Threading.Tasks.Task ScanAndSearchAsync(bool isBoxQr)
    {
        try
        {
            var (granted, permError) = await Services.CameraMediaHelper.EnsureCameraPermissionAsync();
            if (!granted)
            {
                _vm.StatusMessage = permError ?? "Kamera izni gerekli.";
                await AppModalNav.DisplayAlertAsync("Kamera İzni", _vm.StatusMessage, "Tamam");
                return;
            }

            var mode = isBoxQr ? BarcodeScanMode.QrCode : BarcodeScanMode.Ean13;
            var modal = new LiveBarcodeScannerPage(isBoxQr ? "Koli QR Sorgula" : "Ürün EAN-13 Sorgula", mode);
            await AppModalNav.PushModalAsync(modal);
            var code = await modal.WaitForCodeAsync();
            if (string.IsNullOrWhiteSpace(code)) return;

            if (isBoxQr)
            {
                _vm.QueryBoxQrCode = code;
                if (_vm.SearchBoxCommand.CanExecute(null))
                    _vm.SearchBoxCommand.Execute(null);
            }
            else
            {
                _vm.QueryProductEan13 = code;
                if (_vm.SearchProductCommand.CanExecute(null))
                    _vm.SearchProductCommand.Execute(null);
            }
        }
        catch (Exception ex)
        {
            _vm.StatusMessage = $"Tarayıcı açılamadı: {ex.Message}";
        }
    }
}
