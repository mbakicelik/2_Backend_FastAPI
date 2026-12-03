using System;
using System.Collections.Generic;
using System.Globalization;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using SmartWarehouse.Client.Models;

namespace SmartWarehouse.Client.Services;

public interface IWarehouseApiService
{
    Task<HealthCheckResponseDto> CheckHealthAsync(CancellationToken ct = default);
    Task<LiveDetectResponseDto?> LiveDetectFrameAsync(byte[] frameJpeg, bool isSideView, double? tapX = null, double? tapY = null, bool markerOnProduct = true, double? expectedHorizCm1 = null, double? expectedHorizCm2 = null, CancellationToken ct = default);
    Task<DualAngleMeasureResponseDto> MeasureDualAngleAsync(CapturedImageResult topImage, CapturedImageResult sideImage, CancellationToken ct = default);
    Task<ScanCodeResponseDto> ScanCodeFromImageAsync(CapturedImageResult image, CancellationToken ct = default);
    Task<List<ProductSummaryDto>> GetProductsAsync(CancellationToken ct = default);
    Task<ProductCreatedResponseDto> CreateProductAsync(ProductCreateRequestDto request, CancellationToken ct = default);
    Task<List<BoxTypeDto>> GetActiveBoxTypesAsync(CancellationToken ct = default);
    Task<BoxTypeDto> CreateBoxTypeAsync(BoxTypeCreateRequestDto request, CancellationToken ct = default);
    Task<List<ExistingBoxSummaryDto>> GetBoxesAsync(bool onlyOpen = true, CancellationToken ct = default);
    Task<StartBoxResponseDto> StartNewBoxAsync(int boxTypeId, CancellationToken ct = default);
    Task<BoxDetailsResponseDto> AddProductToBoxAsync(string boxQrCode, string ean13, int quantity, bool isWeightConstraintActive = true, CancellationToken ct = default);
    Task<ProductInquiryResponseDto> GetProductByEan13Async(string ean13, CancellationToken ct = default);
    Task<BoxDetailsResponseDto> GetBoxDetailsByQrAsync(string boxQrCode, CancellationToken ct = default);
    Task<BoxDetailsResponseDto> RemoveProductFromBoxAsync(string boxQrCode, string ean13, int? quantityToRemove = null, CancellationToken ct = default);
    Task<BoxDetailsResponseDto> SealBoxAsync(string boxQrCode, CancellationToken ct = default);
    Task<BoxDetailsResponseDto> ShipBoxAsync(string boxQrCode, CancellationToken ct = default);
}

/// <summary>
/// P0-5, P1-3, P2-1, P2-7: Typed HttpClient, CancellationToken, dinamik sunucu adresi,
/// X-API-Key başlığı, proxy-uyumlu POST .../items/remove ve FastAPI `detail` ayrıştırması.
/// </summary>
public class WarehouseApiService : IWarehouseApiService
{
    private readonly HttpClient _httpClient;
    private readonly IServerSettingsService _settings;

    public WarehouseApiService(HttpClient httpClient, IServerSettingsService settings)
    {
        _httpClient = httpClient;
        _settings = settings;
    }

    private HttpRequestMessage CreateRequest(HttpMethod method, string relativePath, HttpContent? content = null)
    {
        var baseUri = _settings.GetValidatedBaseUri();
        var fullUri = new Uri(baseUri, relativePath);
        var req = new HttpRequestMessage(method, fullUri) { Content = content };
        if (!string.IsNullOrWhiteSpace(_settings.ApiKey))
        {
            req.Headers.Add("X-API-Key", _settings.ApiKey);
        }
        return req;
    }

    public async Task<HealthCheckResponseDto> CheckHealthAsync(CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Get, "/health");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<HealthCheckResponseDto>(cancellationToken: ct))!;
    }

    public async Task<LiveDetectResponseDto?> LiveDetectFrameAsync(
        byte[] frameJpeg,
        bool isSideView,
        double? tapX = null,
        double? tapY = null,
        bool markerOnProduct = true,
        double? expectedHorizCm1 = null,
        double? expectedHorizCm2 = null,
        CancellationToken ct = default)
    {
        using var content = new MultipartFormDataContent();
        var frameContent = new ByteArrayContent(frameJpeg);
        frameContent.Headers.ContentType = MediaTypeHeaderValue.Parse("image/jpeg");
        content.Add(frameContent, "frame", "live_frame.jpg");
        content.Add(new StringContent(isSideView ? "true" : "false"), "is_side_view");
        content.Add(new StringContent(markerOnProduct ? "true" : "false"), "marker_on_product");

        if (tapX.HasValue && tapY.HasValue)
        {
            content.Add(new StringContent(tapX.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "tap_x");
            content.Add(new StringContent(tapY.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "tap_y");
        }

        if (expectedHorizCm1.HasValue && expectedHorizCm2.HasValue && expectedHorizCm1.Value >= 1.5 && expectedHorizCm2.Value >= 1.5)
        {
            content.Add(new StringContent(expectedHorizCm1.Value.ToString("0.00", CultureInfo.InvariantCulture)), "expected_horiz_cm_1");
            content.Add(new StringContent(expectedHorizCm2.Value.ToString("0.00", CultureInfo.InvariantCulture)), "expected_horiz_cm_2");
        }

        using var req = CreateRequest(HttpMethod.Post, "/api/v1/vision/live-detect", content);
        using var resp = await _httpClient.SendAsync(req, ct);
        if (!resp.IsSuccessStatusCode)
            return null;
        return await resp.Content.ReadFromJsonAsync<LiveDetectResponseDto>(cancellationToken: ct);
    }

    public async Task<DualAngleMeasureResponseDto> MeasureDualAngleAsync(
        CapturedImageResult topImage, CapturedImageResult sideImage, CancellationToken ct = default)
    {
        using var content = new MultipartFormDataContent();

        var topContent = new ByteArrayContent(topImage.Bytes);
        topContent.Headers.ContentType = MediaTypeHeaderValue.Parse(topImage.ContentType);
        content.Add(topContent, "top_image", topImage.FileName);

        var sideContent = new ByteArrayContent(sideImage.Bytes);
        sideContent.Headers.ContentType = MediaTypeHeaderValue.Parse(sideImage.ContentType);
        content.Add(sideContent, "side_image", sideImage.FileName);

        content.Add(new StringContent(topImage.MarkerOnProduct ? "true" : "false"), "top_marker_on_product");
        content.Add(new StringContent(sideImage.MarkerOnProduct ? "true" : "false"), "side_marker_on_product");

        if (topImage.TapNormX.HasValue && topImage.TapNormY.HasValue)
        {
            content.Add(new StringContent(topImage.TapNormX.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "top_tap_x");
            content.Add(new StringContent(topImage.TapNormY.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "top_tap_y");
            if (topImage.PreviewAspect.HasValue)
                content.Add(new StringContent(topImage.PreviewAspect.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "top_preview_aspect");
        }

        if (sideImage.TapNormX.HasValue && sideImage.TapNormY.HasValue)
        {
            content.Add(new StringContent(sideImage.TapNormX.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "side_tap_x");
            content.Add(new StringContent(sideImage.TapNormY.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "side_tap_y");
            if (sideImage.PreviewAspect.HasValue)
                content.Add(new StringContent(sideImage.PreviewAspect.Value.ToString("0.0000", CultureInfo.InvariantCulture)), "side_preview_aspect");
        }

        using var req = CreateRequest(HttpMethod.Post, "/api/v1/vision/measure-dual-angle", content);
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<DualAngleMeasureResponseDto>(cancellationToken: ct))!;
    }

    public async Task<ScanCodeResponseDto> ScanCodeFromImageAsync(CapturedImageResult image, CancellationToken ct = default)
    {
        using var content = new MultipartFormDataContent();
        var imgContent = new ByteArrayContent(image.Bytes);
        imgContent.Headers.ContentType = MediaTypeHeaderValue.Parse(image.ContentType);
        content.Add(imgContent, "image", image.FileName);

        using var req = CreateRequest(HttpMethod.Post, "/api/v1/vision/scan-code", content);
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<ScanCodeResponseDto>(cancellationToken: ct))!;
    }

    public async Task<List<ProductSummaryDto>> GetProductsAsync(CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Get, "/api/v1/products");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<List<ProductSummaryDto>>(cancellationToken: ct)) ?? new();
    }

    public async Task<ProductCreatedResponseDto> CreateProductAsync(ProductCreateRequestDto request, CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Post, "/api/v1/products", JsonContent.Create(request));
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<ProductCreatedResponseDto>(cancellationToken: ct))!;
    }

    public async Task<List<BoxTypeDto>> GetActiveBoxTypesAsync(CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Get, "/api/v1/box-types?only_active=true");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<List<BoxTypeDto>>(cancellationToken: ct)) ?? new();
    }

    public async Task<BoxTypeDto> CreateBoxTypeAsync(BoxTypeCreateRequestDto request, CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Post, "/api/v1/box-types", JsonContent.Create(request));
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<BoxTypeDto>(cancellationToken: ct))!;
    }

    public async Task<List<ExistingBoxSummaryDto>> GetBoxesAsync(bool onlyOpen = true, CancellationToken ct = default)
    {
        var flag = onlyOpen ? "true" : "false";
        using var req = CreateRequest(HttpMethod.Get, $"/api/v1/boxes?only_open={flag}");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<List<ExistingBoxSummaryDto>>(cancellationToken: ct)) ?? new();
    }

    public async Task<StartBoxResponseDto> StartNewBoxAsync(int boxTypeId, CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Post, "/api/v1/boxes/start", JsonContent.Create(new { box_type_id = boxTypeId }));
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<StartBoxResponseDto>(cancellationToken: ct))!;
    }

    public async Task<BoxDetailsResponseDto> AddProductToBoxAsync(
        string boxQrCode, string ean13, int quantity, bool isWeightConstraintActive = true, CancellationToken ct = default)
    {
        var payload = new { ean13, quantity, is_weight_constraint_active = isWeightConstraintActive };
        using var req = CreateRequest(HttpMethod.Post, $"/api/v1/boxes/{Uri.EscapeDataString(boxQrCode)}/items", JsonContent.Create(payload));
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<BoxDetailsResponseDto>(cancellationToken: ct))!;
    }

    public async Task<ProductInquiryResponseDto> GetProductByEan13Async(string ean13, CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Get, $"/api/v1/products/{Uri.EscapeDataString(ean13)}");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<ProductInquiryResponseDto>(cancellationToken: ct))!;
    }

    public async Task<BoxDetailsResponseDto> GetBoxDetailsByQrAsync(string boxQrCode, CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Get, $"/api/v1/boxes/{Uri.EscapeDataString(boxQrCode)}");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<BoxDetailsResponseDto>(cancellationToken: ct))!;
    }

    public async Task<BoxDetailsResponseDto> RemoveProductFromBoxAsync(
        string boxQrCode, string ean13, int? quantityToRemove = null, CancellationToken ct = default)
    {
        // P2-1: DELETE gövdesini atan proxy'lere karşı POST .../items/remove kullanılır
        var payload = new { ean13, quantity_to_remove = quantityToRemove };
        using var req = CreateRequest(HttpMethod.Post, $"/api/v1/boxes/{Uri.EscapeDataString(boxQrCode)}/items/remove", JsonContent.Create(payload));
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<BoxDetailsResponseDto>(cancellationToken: ct))!;
    }

    public async Task<BoxDetailsResponseDto> SealBoxAsync(string boxQrCode, CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Post, $"/api/v1/boxes/{Uri.EscapeDataString(boxQrCode)}/seal");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<BoxDetailsResponseDto>(cancellationToken: ct))!;
    }

    public async Task<BoxDetailsResponseDto> ShipBoxAsync(string boxQrCode, CancellationToken ct = default)
    {
        using var req = CreateRequest(HttpMethod.Post, $"/api/v1/boxes/{Uri.EscapeDataString(boxQrCode)}/ship");
        using var resp = await _httpClient.SendAsync(req, ct);
        await EnsureSuccessWithDetailAsync(resp, ct);
        return (await resp.Content.ReadFromJsonAsync<BoxDetailsResponseDto>(cancellationToken: ct))!;
    }

    private static async Task EnsureSuccessWithDetailAsync(HttpResponseMessage response, CancellationToken ct)
    {
        if (response.IsSuccessStatusCode) return;

        var rawError = await response.Content.ReadAsStringAsync(ct);
        var parsedDetail = TryExtractProblemDetail(rawError);
        throw new InvalidOperationException($"Sunucu Hatası ({(int)response.StatusCode}): {parsedDetail}");
    }

    /// <summary>P2-7: Ham JSON yerine FastAPI `detail` veya `title` alanını ayrıştırır.</summary>
    private static string TryExtractProblemDetail(string raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "Sunucudan boş hata yanıtı alındı.";
        try
        {
            using var doc = JsonDocument.Parse(raw);
            if (doc.RootElement.TryGetProperty("detail", out var detailProp))
            {
                if (detailProp.ValueKind == JsonValueKind.String)
                    return detailProp.GetString() ?? raw;
                return detailProp.ToString();
            }
            if (doc.RootElement.TryGetProperty("title", out var titleProp) && titleProp.ValueKind == JsonValueKind.String)
                return titleProp.GetString() ?? raw;
        }
        catch
        {
            // JSON değilse ham metni kısaltarak döndür
        }
        return raw.Length > 300 ? raw[..300] + "..." : raw;
    }
}
