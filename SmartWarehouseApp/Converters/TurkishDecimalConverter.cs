using System;
using System.Globalization;
using Microsoft.Maui.Controls;

namespace SmartWarehouse.Client.Converters;

/// <summary>
/// P2-5: tr-TR / en-US kültürlerinden bağımsız virgül/nokta ondalık ayrıştırıcı.
/// Boş metin girişinde binding çökmesini önler.
/// </summary>
public class TurkishDecimalConverter : IValueConverter
{
    public object? Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        if (value == null) return string.Empty;
        if (value is decimal d)
            return d == 0m ? string.Empty : d.ToString("0.##", CultureInfo.InvariantCulture);
        return value.ToString();
    }

    public object? ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        var text = (value as string)?.Trim();
        var isNullable = Nullable.GetUnderlyingType(targetType) != null;

        if (string.IsNullOrEmpty(text))
            return isNullable ? null : 0m;

        var normalized = text.Replace(',', '.');
        if (decimal.TryParse(normalized, NumberStyles.Number, CultureInfo.InvariantCulture, out var result))
            return result;

        return isNullable ? null : 0m;
    }
}
