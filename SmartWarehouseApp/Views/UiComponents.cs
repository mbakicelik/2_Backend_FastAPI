using System;
using System.Threading.Tasks;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Devices;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// Apple / iOS Clean Light ve Dark tasarım diline sahip, Android 60 FPS için
/// gölge-bitmap yükü olmadan optimize edilmiş kart, buton ve mikro-animasyon fabrikası.
/// </summary>
public static class UiComponents
{
    public static readonly Color Navy = Color.FromArgb("#0F172A");
    public static readonly Color BrandPrimary = Color.FromArgb("#1D4ED8");
    public static readonly Color AccentBlue = Color.FromArgb("#2563EB");
    public static readonly Color Indigo = Color.FromArgb("#4F46E5");
    public static readonly Color Emerald = Color.FromArgb("#059669");
    public static readonly Color Amber = Color.FromArgb("#D97706");
    public static readonly Color DangerRed = Color.FromArgb("#E11D48");

    public static readonly Color PageBgLight = Color.FromArgb("#F2F4F8");
    public static readonly Color PageBgDark = Color.FromArgb("#090E1A");
    public static readonly Color CardBgLight = Colors.White;
    public static readonly Color CardBgDark = Color.FromArgb("#131B2E");
    public static readonly Color InputBgLight = Color.FromArgb("#F6F8FC");
    public static readonly Color InputBgDark = Color.FromArgb("#0E1525");
    public static readonly Color StrokeLight = Color.FromArgb("#DDE4F0");
    public static readonly Color StrokeDark = Color.FromArgb("#243047");
    public static readonly Color TextPrimaryLight = Color.FromArgb("#0F172A");
    public static readonly Color TextPrimaryDark = Color.FromArgb("#F8FAFC");
    public static readonly Color TextMutedLight = Color.FromArgb("#64748B");
    public static readonly Color TextMutedDark = Color.FromArgb("#94A3B8");

    public static void TryHapticClick()
    {
        try
        {
            if (HapticFeedback.Default.IsSupported)
                HapticFeedback.Default.Perform(HapticFeedbackType.Click);
        }
        catch
        {
            // Titreşim desteklemeyen cihaz/tabletlerde sessizce geç
        }
    }

    /// <summary>
    /// Hızlı ve hafif beliriş animasyonu (130 ms, yalnızca yeni açılan kartlarda).
    /// </summary>
    public static async Task AnimateEntranceAsync(VisualElement element, int delayMs = 0)
    {
        try
        {
            element.Opacity = 0.65;
            element.TranslationY = 8;
            if (delayMs > 0)
                await Task.Delay(delayMs);

            await Task.WhenAll(
                element.FadeToAsync(1.0, 130, Easing.CubicOut),
                element.TranslateToAsync(0, 0, 140, Easing.CubicOut));
        }
        catch
        {
            element.Opacity = 1;
            element.TranslationY = 0;
        }
    }

    /// <summary>
    /// Ölçüm veya kayıt başarılı olduğunda hızlı başarı parlaması (150 ms pulse).
    /// </summary>
    public static async Task AnimatePulseAsync(VisualElement element, bool withHaptic = true)
    {
        try
        {
            if (withHaptic)
                TryHapticClick();
            await element.ScaleToAsync(1.02, 65, Easing.CubicOut);
            await element.ScaleToAsync(1.0, 85, Easing.CubicOut);
        }
        catch
        {
            element.Scale = 1.0;
        }
    }

    public static void AttachSpringPress(Button button)
    {
        button.Pressed += async (_, _) =>
        {
            TryHapticClick();
            try
            {
                await button.ScaleToAsync(0.97, 45, Easing.CubicOut);
            }
            catch { }
        };
        button.Released += async (_, _) =>
        {
            try
            {
                await button.ScaleToAsync(1.0, 75, Easing.CubicOut);
            }
            catch
            {
                button.Scale = 1.0;
            }
        };
    }

    public static void ApplyPageTheme(ContentPage page)
    {
        page.SetAppThemeColor(VisualElement.BackgroundColorProperty, PageBgLight, PageBgDark);
    }

    public static Border HeroHeader(string badge, string title, string subtitle)
    {
        var badgeLabel = new Label
        {
            Text = badge,
            FontSize = 10.5,
            FontAttributes = FontAttributes.Bold,
            TextColor = Color.FromArgb("#7DD3FC"),
            CharacterSpacing = 0.7
        };

        var badgePill = new Border
        {
            BackgroundColor = Color.FromArgb("#2638BDF8"),
            Stroke = Color.FromArgb("#4D38BDF8"),
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 9 },
            Padding = new Thickness(9, 3),
            HorizontalOptions = LayoutOptions.Start,
            Content = badgeLabel
        };

        var titleLabel = new Label
        {
            Text = title,
            FontSize = 19.5,
            FontAttributes = FontAttributes.Bold,
            TextColor = Colors.White,
            LineBreakMode = LineBreakMode.WordWrap
        };

        var subLabel = new Label
        {
            Text = subtitle,
            FontSize = 12,
            TextColor = Color.FromArgb("#CBD5E1"),
            LineBreakMode = LineBreakMode.WordWrap
        };

        var gradient = new LinearGradientBrush
        {
            StartPoint = new Point(0, 0),
            EndPoint = new Point(1, 1),
            GradientStops = new GradientStopCollection
            {
                new GradientStop(Color.FromArgb("#0F172A"), 0.0f),
                new GradientStop(Color.FromArgb("#1E3A8A"), 0.65f),
                new GradientStop(Color.FromArgb("#312E81"), 1.0f),
            }
        };

        return new Border
        {
            Background = gradient,
            Stroke = Color.FromArgb("#3360A5FA"),
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 20 },
            Padding = new Thickness(16, 14),
            Content = new VerticalStackLayout
            {
                Spacing = 5,
                Children = { badgePill, titleLabel, subLabel }
            }
        };
    }

    public static Border Card(string title, string? subtitle, params View[] children)
    {
        var stack = new VerticalStackLayout { Spacing = 10 };

        var titleLbl = new Label
        {
            Text = title,
            FontSize = 15,
            FontAttributes = FontAttributes.Bold
        };
        titleLbl.SetAppThemeColor(Label.TextColorProperty, TextPrimaryLight, TextPrimaryDark);
        stack.Children.Add(titleLbl);

        if (!string.IsNullOrWhiteSpace(subtitle))
        {
            var subLbl = new Label
            {
                Text = subtitle,
                FontSize = 12,
                Margin = new Thickness(0, -6, 0, 2),
                LineBreakMode = LineBreakMode.WordWrap
            };
            subLbl.SetAppThemeColor(Label.TextColorProperty, TextMutedLight, TextMutedDark);
            stack.Children.Add(subLbl);
        }

        foreach (var child in children)
            stack.Children.Add(child);

        var border = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 18 },
            Padding = new Thickness(15),
            Content = stack
        };
        border.SetAppThemeColor(VisualElement.BackgroundColorProperty, CardBgLight, CardBgDark);
        border.SetAppThemeColor(Border.StrokeProperty, StrokeLight, StrokeDark);
        return border;
    }

    public static VerticalStackLayout LabeledField(string label, View inputView)
    {
        var lbl = new Label
        {
            Text = label,
            FontSize = 12,
            FontAttributes = FontAttributes.Bold,
            Margin = new Thickness(3, 0, 0, 0)
        };
        lbl.SetAppThemeColor(Label.TextColorProperty, TextMutedLight, TextMutedDark);

        if (inputView is Entry entry)
        {
            entry.FontSize = 14;
            entry.SetAppThemeColor(Entry.TextColorProperty, TextPrimaryLight, TextPrimaryDark);
            entry.SetAppThemeColor(Entry.PlaceholderColorProperty, TextMutedLight, TextMutedDark);
        }
        else if (inputView is Picker picker)
        {
            picker.FontSize = 14;
            picker.SetAppThemeColor(Picker.TextColorProperty, TextPrimaryLight, TextPrimaryDark);
            picker.SetAppThemeColor(Picker.TitleColorProperty, TextMutedLight, TextMutedDark);
        }

        var box = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 12 },
            Padding = new Thickness(11, 2),
            Content = inputView
        };
        box.SetAppThemeColor(VisualElement.BackgroundColorProperty, InputBgLight, InputBgDark);
        box.SetAppThemeColor(Border.StrokeProperty, StrokeLight, StrokeDark);

        if (inputView is VisualElement ve)
        {
            ve.Focused += (_, _) =>
            {
                box.Stroke = AccentBlue;
                box.StrokeThickness = 1.6;
            };
            ve.Unfocused += (_, _) =>
            {
                box.SetAppThemeColor(Border.StrokeProperty, StrokeLight, StrokeDark);
                box.StrokeThickness = 1;
            };
        }

        return new VerticalStackLayout
        {
            Spacing = 4,
            Children = { lbl, box }
        };
    }

    public static Grid TwoColGrid(View left, View right, double spacing = 8)
    {
        var grid = new Grid
        {
            ColumnSpacing = spacing,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(GridLength.Star)
            }
        };
        grid.Add(left, 0, 0);
        grid.Add(right, 1, 0);
        return grid;
    }

    public static Button StyledButton(
        string text,
        Color bgColor,
        Color? textColor = null,
        bool bold = true,
        double height = 45,
        double fontSize = 13.5)
    {
        var btn = new Button
        {
            Text = text,
            BackgroundColor = bgColor,
            TextColor = textColor ?? Colors.White,
            FontAttributes = bold ? FontAttributes.Bold : FontAttributes.None,
            FontSize = fontSize,
            CornerRadius = 13,
            HeightRequest = height,
            MinimumHeightRequest = Math.Min(32, height),
            MinimumWidthRequest = 32,
            Padding = new Thickness(12, 4),
            LineBreakMode = LineBreakMode.TailTruncation
        };
        AttachSpringPress(btn);
        return btn;
    }

    public static Button OutlineButton(string text, double height = 43, double fontSize = 13)
    {
        var btn = new Button
        {
            Text = text,
            FontSize = fontSize,
            FontAttributes = FontAttributes.Bold,
            CornerRadius = 13,
            HeightRequest = height,
            MinimumHeightRequest = Math.Min(32, height),
            MinimumWidthRequest = 32,
            BorderWidth = 1.2,
            Padding = new Thickness(12, 4),
            LineBreakMode = LineBreakMode.TailTruncation
        };
        btn.SetAppThemeColor(VisualElement.BackgroundColorProperty, Color.FromArgb("#F8FAFC"), Color.FromArgb("#162036"));
        btn.SetAppThemeColor(Button.TextColorProperty, BrandPrimary, Color.FromArgb("#93C5FD"));
        btn.SetAppThemeColor(Button.BorderColorProperty, StrokeLight, StrokeDark);
        AttachSpringPress(btn);
        return btn;
    }

    public static Border StatusBanner(string statusPropertyName, string isBusyPropertyName)
    {
        var spinner = new ActivityIndicator
        {
            WidthRequest = 18,
            HeightRequest = 18,
            Color = AccentBlue,
            VerticalOptions = LayoutOptions.Center
        };
        spinner.SetBinding(ActivityIndicator.IsRunningProperty, isBusyPropertyName);
        spinner.SetBinding(VisualElement.IsVisibleProperty, isBusyPropertyName);

        var lbl = new Label
        {
            FontSize = 12.5,
            LineBreakMode = LineBreakMode.WordWrap,
            VerticalOptions = LayoutOptions.Center
        };
        lbl.SetAppThemeColor(Label.TextColorProperty, TextPrimaryLight, TextPrimaryDark);
        lbl.SetBinding(Label.TextProperty, statusPropertyName);

        var grid = new Grid
        {
            ColumnSpacing = 10,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Auto),
                new ColumnDefinition(GridLength.Star)
            }
        };
        grid.Add(spinner, 0, 0);
        grid.Add(lbl, 1, 0);

        var border = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 14 },
            Padding = new Thickness(13, 10),
            Content = grid
        };
        border.SetAppThemeColor(VisualElement.BackgroundColorProperty, Color.FromArgb("#EFF6FF"), Color.FromArgb("#172554"));
        border.SetAppThemeColor(Border.StrokeProperty, Color.FromArgb("#BFDBFE"), Color.FromArgb("#1E40AF"));

        lbl.PropertyChanged += async (_, args) =>
        {
            if (args.PropertyName != nameof(Label.Text)) return;
            var txt = lbl.Text ?? string.Empty;
            bool isSuccess = txt.Contains("✓", StringComparison.Ordinal) ||
                             txt.Contains("tamamlandı", StringComparison.OrdinalIgnoreCase) ||
                             txt.Contains("kaydedildi", StringComparison.OrdinalIgnoreCase) ||
                             txt.Contains("başarıyla", StringComparison.OrdinalIgnoreCase) ||
                             txt.Contains("eklendi", StringComparison.OrdinalIgnoreCase) ||
                             txt.Contains("mühürlendi", StringComparison.OrdinalIgnoreCase) ||
                             txt.Contains("onaylandı", StringComparison.OrdinalIgnoreCase);
            bool isError = txt.Contains("hata", StringComparison.OrdinalIgnoreCase) ||
                           txt.Contains("başarısız", StringComparison.OrdinalIgnoreCase) ||
                           txt.Contains("bulunamadı", StringComparison.OrdinalIgnoreCase);

            if (isSuccess)
            {
                border.SetAppThemeColor(VisualElement.BackgroundColorProperty, Color.FromArgb("#ECFDF5"), Color.FromArgb("#064E3B"));
                border.SetAppThemeColor(Border.StrokeProperty, Color.FromArgb("#A7F3D0"), Color.FromArgb("#059669"));
                await AnimatePulseAsync(border, withHaptic: true);
            }
            else if (isError)
            {
                border.SetAppThemeColor(VisualElement.BackgroundColorProperty, Color.FromArgb("#FFF1F2"), Color.FromArgb("#4C0519"));
                border.SetAppThemeColor(Border.StrokeProperty, Color.FromArgb("#FECDD3"), Color.FromArgb("#E11D48"));
            }
            else
            {
                border.SetAppThemeColor(VisualElement.BackgroundColorProperty, Color.FromArgb("#EFF6FF"), Color.FromArgb("#172554"));
                border.SetAppThemeColor(Border.StrokeProperty, Color.FromArgb("#BFDBFE"), Color.FromArgb("#1E40AF"));
            }
        };

        return border;
    }

    public static Border ListItemCard(View content)
    {
        var border = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 13 },
            Padding = new Thickness(12, 10),
            Margin = new Thickness(0, 0, 0, 6),
            Content = content
        };
        border.SetAppThemeColor(VisualElement.BackgroundColorProperty, InputBgLight, InputBgDark);
        border.SetAppThemeColor(Border.StrokeProperty, StrokeLight, StrokeDark);
        return border;
    }
}
