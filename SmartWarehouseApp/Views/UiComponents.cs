using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// Tüm sayfalar arasında tutarlı, responsive (taşma yapmayan) ve koyu/açık tema uyumlu
/// modern kart tabanlı UI bileşen fabrikası.
/// </summary>
public static class UiComponents
{
    public static readonly Color Navy = Color.FromArgb("#0F172A");
    public static readonly Color BrandPrimary = Color.FromArgb("#1E3A5F");
    public static readonly Color AccentBlue = Color.FromArgb("#2563EB");
    public static readonly Color Emerald = Color.FromArgb("#059669");
    public static readonly Color Amber = Color.FromArgb("#D97706");
    public static readonly Color DangerRed = Color.FromArgb("#DC2626");

    public static readonly Color PageBgLight = Color.FromArgb("#F1F5F9");
    public static readonly Color PageBgDark = Color.FromArgb("#0B1120");
    public static readonly Color CardBgLight = Colors.White;
    public static readonly Color CardBgDark = Color.FromArgb("#1E293B");
    public static readonly Color InputBgLight = Color.FromArgb("#F8FAFC");
    public static readonly Color InputBgDark = Color.FromArgb("#0F172A");
    public static readonly Color StrokeLight = Color.FromArgb("#E2E8F0");
    public static readonly Color StrokeDark = Color.FromArgb("#334155");
    public static readonly Color TextPrimaryLight = Color.FromArgb("#0F172A");
    public static readonly Color TextPrimaryDark = Color.FromArgb("#F8FAFC");
    public static readonly Color TextMutedLight = Color.FromArgb("#64748B");
    public static readonly Color TextMutedDark = Color.FromArgb("#94A3B8");

    public static void ApplyPageTheme(ContentPage page)
    {
        page.SetAppThemeColor(VisualElement.BackgroundColorProperty, PageBgLight, PageBgDark);
    }

    public static Border HeroHeader(string badge, string title, string subtitle)
    {
        var badgeLabel = new Label
        {
            Text = badge,
            FontSize = 11,
            FontAttributes = FontAttributes.Bold,
            TextColor = Color.FromArgb("#93C5FD"),
            CharacterSpacing = 0.6
        };

        var titleLabel = new Label
        {
            Text = title,
            FontSize = 19,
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

        return new Border
        {
            BackgroundColor = Navy,
            StrokeThickness = 0,
            StrokeShape = new RoundRectangle { CornerRadius = 16 },
            Padding = new Thickness(16, 14),
            Content = new VerticalStackLayout
            {
                Spacing = 4,
                Children = { badgeLabel, titleLabel, subLabel }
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
            StrokeShape = new RoundRectangle { CornerRadius = 14 },
            Padding = new Thickness(14),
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
            Margin = new Thickness(2, 0, 0, 0)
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
            StrokeShape = new RoundRectangle { CornerRadius = 10 },
            Padding = new Thickness(10, 2),
            Content = inputView
        };
        box.SetAppThemeColor(VisualElement.BackgroundColorProperty, InputBgLight, InputBgDark);
        box.SetAppThemeColor(Border.StrokeProperty, StrokeLight, StrokeDark);

        return new VerticalStackLayout
        {
            Spacing = 4,
            Children = { lbl, box }
        };
    }

    /// <summary>
    /// İki bileşeni ekran genişliğine tam %50-%50 sığdıran Grid.
    /// HorizontalStackLayout kaynaklı sağa taşma/kesilme hatalarını tamamen ortadan kaldırır.
    /// </summary>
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
        double height = 44,
        double fontSize = 13)
    {
        return new Button
        {
            Text = text,
            BackgroundColor = bgColor,
            TextColor = textColor ?? Colors.White,
            FontAttributes = bold ? FontAttributes.Bold : FontAttributes.None,
            FontSize = fontSize,
            CornerRadius = 10,
            HeightRequest = height,
            Padding = new Thickness(10, 6),
            LineBreakMode = LineBreakMode.TailTruncation
        };
    }

    public static Button OutlineButton(string text, double height = 42, double fontSize = 13)
    {
        var btn = new Button
        {
            Text = text,
            FontSize = fontSize,
            FontAttributes = FontAttributes.Bold,
            CornerRadius = 10,
            HeightRequest = height,
            BorderWidth = 1,
            Padding = new Thickness(10, 6),
            LineBreakMode = LineBreakMode.TailTruncation
        };
        btn.SetAppThemeColor(VisualElement.BackgroundColorProperty, Color.FromArgb("#F8FAFC"), Color.FromArgb("#0F172A"));
        btn.SetAppThemeColor(Button.TextColorProperty, BrandPrimary, Color.FromArgb("#93C5FD"));
        btn.SetAppThemeColor(Button.BorderColorProperty, StrokeLight, StrokeDark);
        return btn;
    }

    public static Border StatusBanner(string statusPropertyName, string isBusyPropertyName)
    {
        var spinner = new ActivityIndicator
        {
            WidthRequest = 20,
            HeightRequest = 20,
            Color = AccentBlue,
            VerticalOptions = LayoutOptions.Center
        };
        spinner.SetBinding(ActivityIndicator.IsRunningProperty, isBusyPropertyName);
        spinner.SetBinding(VisualElement.IsVisibleProperty, isBusyPropertyName);

        var lbl = new Label
        {
            FontSize = 13,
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
            StrokeShape = new RoundRectangle { CornerRadius = 12 },
            Padding = new Thickness(12, 10),
            Content = grid
        };
        border.SetAppThemeColor(VisualElement.BackgroundColorProperty, Color.FromArgb("#EFF6FF"), Color.FromArgb("#172554"));
        border.SetAppThemeColor(Border.StrokeProperty, Color.FromArgb("#BFDBFE"), Color.FromArgb("#1E40AF"));
        return border;
    }

    public static Border ListItemCard(View content)
    {
        var border = new Border
        {
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 10 },
            Padding = new Thickness(12, 10),
            Margin = new Thickness(0, 0, 0, 6),
            Content = content
        };
        border.SetAppThemeColor(VisualElement.BackgroundColorProperty, InputBgLight, InputBgDark);
        border.SetAppThemeColor(Border.StrokeProperty, StrokeLight, StrokeDark);
        return border;
    }
}
