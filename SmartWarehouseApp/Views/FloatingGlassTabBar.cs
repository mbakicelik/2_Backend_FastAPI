using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using Microsoft.Maui;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

public interface ITabActivatable
{
    Task OnTabActivatedAsync();
}

/// <summary>
/// Tek-host sekme mimarisinde tüm sayfaların modal ve uyarı pencerelerini
/// aktif ana pencere üzerinden güvenle açmasını sağlayan hafif yardımcı.
/// </summary>
public static class AppModalNav
{
    private static Page? RootPage => Application.Current?.Windows.Count > 0
        ? Application.Current.Windows[0].Page
        : null;

    public static Task PushModalAsync(Page modal)
    {
        var root = RootPage ?? throw new InvalidOperationException("Ana sayfa bulunamadı.");
        return root.Navigation.PushModalAsync(modal);
    }

    public static Task DisplayAlertAsync(string title, string message, string cancel)
    {
        var root = RootPage;
        return root != null ? root.DisplayAlertAsync(title, message, cancel) : Task.CompletedTask;
    }
}

public sealed record FloatingTabDefinition(string Title, string Route, string IconKey);

/// <summary>
/// Android'de 2-3 saniyelik Shell Fragment yeniden oluşturma donmalarını tamamen ortadan kaldıran
/// tek-host ana sayfa. Tüm 5 sekme içeriği önbellekte tutulur, geçişler yalnızca IsVisible
/// değişimiyle (&lt;1 ms) yapılır; altta TEK kalıcı iOS Floating Glass Pill Bar 60 FPS kayar.
/// </summary>
public sealed class MainHostPage : ContentPage
{
    private readonly ContentPage[] _pages;
    private readonly View?[] _attachedViews;
    private readonly Grid _contentLayer;
    private readonly IosFloatingGlassTabBar _floatingBar;
    private int _activeIndex = -1;

    public MainHostPage(ContentPage[] pages)
    {
        _pages = pages;
        _attachedViews = new View?[pages.Length];

        Shell.SetNavBarIsVisible(this, false);
        Shell.SetTabBarIsVisible(this, false);
        UiComponents.ApplyPageTheme(this);

        _contentLayer = new Grid
        {
            RowDefinitions = { new RowDefinition(GridLength.Star) },
            ColumnDefinitions = { new ColumnDefinition(GridLength.Star) }
        };

        _floatingBar = new IosFloatingGlassTabBar(FloatingTabChrome.Tabs, 0, SelectTabAsync);

        var root = new Grid
        {
            RowDefinitions = { new RowDefinition(GridLength.Star) },
            ColumnDefinitions = { new ColumnDefinition(GridLength.Star) }
        };
        root.Add(_contentLayer);
        root.Add(_floatingBar);

        Content = root;

        // İlk açılışta yalnızca 0. sekmeyi (Ölçüm) bağla -> çok hızlı başlangıç
        AttachTabIfNeeded(0);
        _activeIndex = 0;
        if (_attachedViews[0] != null)
            _attachedViews[0]!.IsVisible = true;
    }

    private void AttachTabIfNeeded(int index)
    {
        if (_attachedViews[index] != null)
            return;

        var page = _pages[index];
        var view = page.Content;
        if (view == null)
            return;

        page.Content = null;
        view.BindingContext = page.BindingContext;
        view.IsVisible = false;

        if (view is ScrollView sv && sv.Content is Layout rootLayout)
        {
            var p = rootLayout.Padding;
            rootLayout.Padding = new Thickness(
                p.Left,
                Math.Max(p.Top, 12),
                p.Right,
                Math.Max(p.Bottom, 102));
        }

        _attachedViews[index] = view;
        _contentLayer.Add(view);
    }

    private async Task SelectTabAsync(int newIndex)
    {
        if (newIndex < 0 || newIndex >= _pages.Length || newIndex == _activeIndex)
            return;

        int oldIndex = _activeIndex;
        _activeIndex = newIndex;

        AttachTabIfNeeded(newIndex);

        var oldView = oldIndex >= 0 ? _attachedViews[oldIndex] : null;
        var newView = _attachedViews[newIndex];

        if (oldView != null)
            oldView.IsVisible = false;

        if (newView != null)
        {
            newView.IsVisible = true;
            newView.Opacity = 0.82;
            _ = newView.FadeToAsync(1.0, 110, Easing.CubicOut);
        }

        // Kalıcı alt bar kapsülü hiç yeniden yaratılmadan 60 FPS akıcı kayar!
        await _floatingBar.SetActiveIndexAnimatedAsync(newIndex);

        // Veri yenileme (varsa) animasyonu bloklamadan arka planda çalışır
        if (_pages[newIndex] is ITabActivatable activatable)
        {
            _ = activatable.OnTabActivatedAsync();
        }
    }
}

public static class FloatingTabChrome
{
    public static readonly IReadOnlyList<FloatingTabDefinition> Tabs = new[]
    {
        new FloatingTabDefinition("Ölçüm", "measurement", "measure"),
        new FloatingTabDefinition("Koli Tipi", "boxtypes", "boxtype"),
        new FloatingTabDefinition("Paketle", "packing", "packing"),
        new FloatingTabDefinition("Sorgula", "inquiry", "inquiry"),
        new FloatingTabDefinition("Ayarlar", "settings", "settings"),
    };
}

/// <summary>
/// Tekil, kalıcı iOS Floating Glass Pill Bar — sekme değişiminde yeniden oluşturulmaz,
/// aktif mavi kapsül akıcı şekilde hedef sekmeye kayar ve aktif ikon yaylanır.
/// </summary>
public sealed class IosFloatingGlassTabBar : ContentView
{
    private readonly IReadOnlyList<FloatingTabDefinition> _tabs;
    private readonly Border _slidingPill;
    private readonly List<Image> _icons = new();
    private readonly List<Label> _labels = new();
    private int _activeIndex;
    private double _slotWidth;

    public IosFloatingGlassTabBar(
        IReadOnlyList<FloatingTabDefinition> tabs,
        int initialIndex,
        Func<int, Task> onSelectTab)
    {
        _tabs = tabs;
        _activeIndex = initialIndex;

        HorizontalOptions = LayoutOptions.Fill;
        VerticalOptions = LayoutOptions.End;
        Margin = new Thickness(14, 0, 14, 12);

        _slidingPill = new Border
        {
            StrokeThickness = 0,
            StrokeShape = new RoundRectangle { CornerRadius = 21 },
            HorizontalOptions = LayoutOptions.Start,
            VerticalOptions = LayoutOptions.Fill,
            Margin = new Thickness(4, 5),
            InputTransparent = true
        };
        _slidingPill.SetAppThemeColor(
            VisualElement.BackgroundColorProperty,
            Color.FromArgb("#222563EB"),
            Color.FromArgb("#3338BDF8"));

        var tabsGrid = new Grid
        {
            ColumnSpacing = 0,
            Padding = new Thickness(4, 0)
        };
        for (int i = 0; i < tabs.Count; i++)
            tabsGrid.ColumnDefinitions.Add(new ColumnDefinition(GridLength.Star));

        for (int i = 0; i < tabs.Count; i++)
        {
            int idx = i;
            var tab = tabs[idx];

            var icon = new Image
            {
                WidthRequest = 22,
                HeightRequest = 22,
                Aspect = Aspect.AspectFit,
                HorizontalOptions = LayoutOptions.Center,
                VerticalOptions = LayoutOptions.Center,
                InputTransparent = true
            };
            _icons.Add(icon);

            var lbl = new Label
            {
                Text = tab.Title,
                HorizontalTextAlignment = TextAlignment.Center,
                LineBreakMode = LineBreakMode.TailTruncation,
                InputTransparent = true
            };
            _labels.Add(lbl);

            var itemStack = new VerticalStackLayout
            {
                Spacing = 2,
                HorizontalOptions = LayoutOptions.Center,
                VerticalOptions = LayoutOptions.Center,
                Padding = new Thickness(2, 5),
                Children = { icon, lbl }
            };

            var hitBox = new Grid
            {
                BackgroundColor = Colors.Transparent,
                Children = { itemStack }
            };
            var tap = new TapGestureRecognizer();
            tap.Tapped += async (_, _) =>
            {
                UiComponents.TryHapticClick();
                if (idx == _activeIndex)
                {
                    await BounceIconAsync(icon);
                    return;
                }
                await onSelectTab(idx);
            };
            hitBox.GestureRecognizers.Add(tap);

            tabsGrid.Add(hitBox, idx, 0);
        }

        ApplyVisualState(initialIndex);

        var innerOverlay = new Grid
        {
            Children = { _slidingPill, tabsGrid }
        };

        var glassShell = new Border
        {
            HeightRequest = 62,
            MaximumWidthRequest = 460,
            HorizontalOptions = LayoutOptions.Fill,
            StrokeThickness = 1.4,
            StrokeShape = new RoundRectangle { CornerRadius = 28 },
            Content = innerOverlay
        };
        glassShell.SetAppThemeColor(
            VisualElement.BackgroundColorProperty,
            Color.FromArgb("#F5FFFFFF"),
            Color.FromArgb("#F0131B2E"));
        glassShell.SetAppThemeColor(
            Border.StrokeProperty,
            Color.FromArgb("#CBD5E1"),
            Color.FromArgb("#334155"));

        innerOverlay.SizeChanged += (_, _) =>
        {
            double w = innerOverlay.Width - 8;
            if (w <= 10 || _tabs.Count <= 0) return;
            _slotWidth = w / _tabs.Count;
            _slidingPill.WidthRequest = Math.Max(44, _slotWidth - 8);
            _slidingPill.TranslationX = 4 + _activeIndex * _slotWidth;
        };

        Content = glassShell;
    }

    private void ApplyVisualState(int selectedIndex)
    {
        for (int i = 0; i < _tabs.Count; i++)
        {
            bool sel = i == selectedIndex;
            _icons[i].Source = $"nav_{_tabs[i].IconKey}_{(sel ? "on" : "off")}.png";
            _labels[i].FontSize = sel ? 10.5 : 10;
            _labels[i].FontAttributes = sel ? FontAttributes.Bold : FontAttributes.None;
            if (sel)
            {
                _labels[i].SetAppThemeColor(Label.TextColorProperty, Color.FromArgb("#1D4ED8"), Color.FromArgb("#38BDF8"));
            }
            else
            {
                _labels[i].SetAppThemeColor(Label.TextColorProperty, Color.FromArgb("#64748B"), Color.FromArgb("#94A3B8"));
            }
        }
    }

    public async Task SetActiveIndexAnimatedAsync(int newIndex)
    {
        _activeIndex = newIndex;
        ApplyVisualState(newIndex);

        try
        {
            var tasks = new List<Task>(2);
            if (_slotWidth > 10)
            {
                double targetX = 4 + newIndex * _slotWidth;
                tasks.Add(_slidingPill.TranslateToAsync(targetX, 0, 175, Easing.CubicOut));
            }
            if (newIndex >= 0 && newIndex < _icons.Count)
            {
                tasks.Add(BounceIconAsync(_icons[newIndex]));
            }
            if (tasks.Count > 0)
                await Task.WhenAll(tasks);
        }
        catch
        {
            if (_slotWidth > 10)
                _slidingPill.TranslationX = 4 + newIndex * _slotWidth;
        }
    }

    private static async Task BounceIconAsync(View icon)
    {
        try
        {
            await icon.ScaleToAsync(1.18, 70, Easing.CubicOut);
            await icon.ScaleToAsync(1.0, 95, Easing.CubicOut);
        }
        catch
        {
            icon.Scale = 1.0;
        }
    }
}
