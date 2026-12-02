using System.Collections.Generic;
using System.Text.Json.Serialization;

namespace SmartWarehouse.Client.Models;

public class HealthCheckResponseDto
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = string.Empty;

    [JsonPropertyName("calibration_mode")]
    public string CalibrationMode { get; set; } = string.Empty;

    [JsonPropertyName("marker_size_mm")]
    public decimal MarkerSizeMm { get; set; }

    [JsonPropertyName("database_connected")]
    public bool? DatabaseConnected { get; set; }
}

public class DualAngleMeasureResponseDto
{
    [JsonPropertyName("width")]
    public decimal Width { get; set; }

    [JsonPropertyName("length")]
    public decimal Length { get; set; }

    [JsonPropertyName("height")]
    public decimal Height { get; set; }

    [JsonPropertyName("volume_cm3")]
    public decimal VolumeCm3 { get; set; }

    [JsonPropertyName("detected_barcode")]
    public string? DetectedBarcode { get; set; }

    [JsonPropertyName("detected_label_code")]
    public string? DetectedLabelCode { get; set; }

    [JsonPropertyName("detected_product_name")]
    public string? DetectedProductName { get; set; }

    [JsonPropertyName("marker_detected")]
    public bool MarkerDetected { get; set; }

    [JsonPropertyName("marker_id")]
    public int MarkerId { get; set; }

    [JsonPropertyName("marker_size_mm")]
    public decimal MarkerSizeMm { get; set; }

    [JsonPropertyName("ppm_top")]
    public decimal PpmTop { get; set; }

    [JsonPropertyName("ppm_side")]
    public decimal PpmSide { get; set; }

    [JsonPropertyName("confidence")]
    public decimal Confidence { get; set; }

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; set; } = new();

    [JsonPropertyName("top_preview_base64")]
    public string? TopPreviewBase64 { get; set; }

    [JsonPropertyName("side_preview_base64")]
    public string? SidePreviewBase64 { get; set; }

    [JsonPropertyName("top_rectified_base64")]
    public string? TopRectifiedBase64 { get; set; }

    [JsonPropertyName("side_rectified_base64")]
    public string? SideRectifiedBase64 { get; set; }

    [JsonPropertyName("top_rectified_width_px")]
    public int? TopRectifiedWidthPx { get; set; }

    [JsonPropertyName("top_rectified_height_px")]
    public int? TopRectifiedHeightPx { get; set; }

    [JsonPropertyName("side_rectified_width_px")]
    public int? SideRectifiedWidthPx { get; set; }

    [JsonPropertyName("side_rectified_height_px")]
    public int? SideRectifiedHeightPx { get; set; }

    [JsonPropertyName("top_box_norm")]
    public List<double>? TopBoxNorm { get; set; }

    [JsonPropertyName("side_box_norm")]
    public List<double>? SideBoxNorm { get; set; }

    [JsonPropertyName("top_quad_norm")]
    public List<double>? TopQuadNorm { get; set; }

    [JsonPropertyName("side_quad_norm")]
    public List<double>? SideQuadNorm { get; set; }

    [JsonPropertyName("top_alt_quads_norm")]
    public List<List<double>>? TopAltQuadsNorm { get; set; }

    [JsonPropertyName("side_alt_quads_norm")]
    public List<List<double>>? SideAltQuadsNorm { get; set; }
}

public class ScanCodeResponseDto
{
    [JsonPropertyName("detected_code")]
    public string? DetectedCode { get; set; }

    [JsonPropertyName("code_type")]
    public string? CodeType { get; set; }

    [JsonPropertyName("decoder_used")]
    public string? DecoderUsed { get; set; }
}

public class LiveDetectResponseDto
{
    [JsonPropertyName("marker_detected")]
    public bool MarkerDetected { get; set; }

    [JsonPropertyName("marker_id")]
    public int? MarkerId { get; set; }

    [JsonPropertyName("marker_quad_norm")]
    public List<double>? MarkerQuadNorm { get; set; }

    [JsonPropertyName("product_detected")]
    public bool ProductDetected { get; set; }

    [JsonPropertyName("product_quad_norm")]
    public List<double>? ProductQuadNorm { get; set; }

    [JsonPropertyName("product_polygon_norm")]
    public List<double>? ProductPolygonNorm { get; set; }

    [JsonPropertyName("estimated_primary_cm")]
    public double? EstimatedPrimaryCm { get; set; }

    [JsonPropertyName("estimated_secondary_cm")]
    public double? EstimatedSecondaryCm { get; set; }

    [JsonPropertyName("ppm")]
    public double? Ppm { get; set; }

    [JsonPropertyName("confidence")]
    public double Confidence { get; set; }

    [JsonPropertyName("method")]
    public string? Method { get; set; }

    [JsonPropertyName("status_hint")]
    public string StatusHint { get; set; } = string.Empty;
}

public class ProductCreateRequestDto
{
    [JsonPropertyName("product_code")]
    public string ProductCode { get; set; } = string.Empty;

    [JsonPropertyName("product_name")]
    public string ProductName { get; set; } = string.Empty;

    [JsonPropertyName("ean13")]
    public string? Ean13 { get; set; }

    [JsonPropertyName("width")]
    public decimal Width { get; set; }

    [JsonPropertyName("length")]
    public decimal Length { get; set; }

    [JsonPropertyName("height")]
    public decimal Height { get; set; }

    [JsonPropertyName("weight")]
    public decimal? Weight { get; set; }

    [JsonPropertyName("is_weight_constraint_active")]
    public bool IsWeightConstraintActive { get; set; } = true;
}

public class BinPackingRecommendationItemDto
{
    [JsonPropertyName("box_type_id")]
    public int BoxTypeId { get; set; }

    [JsonPropertyName("type_code")]
    public string TypeCode { get; set; } = string.Empty;

    [JsonPropertyName("type_name")]
    public string TypeName { get; set; } = string.Empty;

    [JsonPropertyName("max_geometric_count")]
    public int MaxGeometricCount { get; set; }

    [JsonPropertyName("max_weight_count")]
    public int? MaxWeightCount { get; set; }

    [JsonPropertyName("recommended_count")]
    public int RecommendedCount { get; set; }

    [JsonPropertyName("volume_utilization_pct")]
    public decimal VolumeUtilizationPct { get; set; }

    [JsonPropertyName("estimated_total_weight_kg")]
    public decimal EstimatedTotalWeightKg { get; set; }

    [JsonPropertyName("limiting_factor")]
    public string LimitingFactor { get; set; } = string.Empty;

    public string SummaryLine => $"{TypeCode} ({TypeName}): {RecommendedCount} adet sığar (Hacim Verimi: %{VolumeUtilizationPct})";
}

public class BinPackingSimulationDto
{
    [JsonPropertyName("product_volume_cm3")]
    public decimal ProductVolumeCm3 { get; set; }

    [JsonPropertyName("is_weight_constraint_active")]
    public bool IsWeightConstraintActive { get; set; }

    [JsonPropertyName("recommendations")]
    public List<BinPackingRecommendationItemDto> Recommendations { get; set; } = new();

    [JsonPropertyName("summary_text")]
    public string SummaryText { get; set; } = string.Empty;
}

public class ProductCreatedResponseDto
{
    [JsonPropertyName("product")]
    public ProductSummaryDto Product { get; set; } = new();

    [JsonPropertyName("bin_packing_simulation")]
    public BinPackingSimulationDto BinPackingSimulation { get; set; } = new();
}

public class ProductSummaryDto
{
    [JsonPropertyName("product_id")]
    public int ProductId { get; set; }

    [JsonPropertyName("product_code")]
    public string ProductCode { get; set; } = string.Empty;

    [JsonPropertyName("product_name")]
    public string ProductName { get; set; } = string.Empty;

    [JsonPropertyName("ean13")]
    public string Ean13 { get; set; } = string.Empty;

    [JsonPropertyName("width")]
    public decimal Width { get; set; }

    [JsonPropertyName("length")]
    public decimal Length { get; set; }

    [JsonPropertyName("height")]
    public decimal Height { get; set; }

    [JsonPropertyName("volume_cm3")]
    public decimal VolumeCm3 { get; set; }

    [JsonPropertyName("weight_kg")]
    public decimal? WeightKg { get; set; }

    public string DisplayTitle => $"{Ean13} — {ProductName} ({Width}x{Length}x{Height} cm)";
}

public class BoxTypeDto
{
    [JsonPropertyName("box_type_id")]
    public int BoxTypeId { get; set; }

    [JsonPropertyName("type_code")]
    public string TypeCode { get; set; } = string.Empty;

    [JsonPropertyName("type_name")]
    public string TypeName { get; set; } = string.Empty;

    [JsonPropertyName("width")]
    public decimal Width { get; set; }

    [JsonPropertyName("length")]
    public decimal Length { get; set; }

    [JsonPropertyName("height")]
    public decimal Height { get; set; }

    [JsonPropertyName("max_volume_cm3")]
    public decimal MaxVolumeCm3 { get; set; }

    [JsonPropertyName("max_weight_capacity_kg")]
    public decimal? MaxWeightCapacityKg { get; set; }

    [JsonPropertyName("is_active")]
    public bool IsActive { get; set; } = true;

    public string DisplayTitle => $"{TypeCode} - {TypeName} ({Width}x{Length}x{Height} cm)";
}

public class BoxTypeCreateRequestDto
{
    [JsonPropertyName("type_code")]
    public string TypeCode { get; set; } = string.Empty;

    [JsonPropertyName("type_name")]
    public string TypeName { get; set; } = string.Empty;

    [JsonPropertyName("width")]
    public decimal Width { get; set; }

    [JsonPropertyName("length")]
    public decimal Length { get; set; }

    [JsonPropertyName("height")]
    public decimal Height { get; set; }

    [JsonPropertyName("max_weight_capacity")]
    public decimal? MaxWeightCapacity { get; set; }

    [JsonPropertyName("is_active")]
    public bool IsActive { get; set; } = true;
}

public class ExistingBoxSummaryDto
{
    [JsonPropertyName("box_id")]
    public int BoxId { get; set; }

    [JsonPropertyName("box_qr_code")]
    public string BoxQrCode { get; set; } = string.Empty;

    [JsonPropertyName("box_type_id")]
    public int BoxTypeId { get; set; }

    [JsonPropertyName("box_type_code")]
    public string BoxTypeCode { get; set; } = string.Empty;

    [JsonPropertyName("box_type_name")]
    public string BoxTypeName { get; set; } = string.Empty;

    [JsonPropertyName("status")]
    public int Status { get; set; }

    [JsonPropertyName("status_text")]
    public string StatusText { get; set; } = string.Empty;

    [JsonPropertyName("current_volume_cm3")]
    public decimal CurrentVolumeCm3 { get; set; }

    [JsonPropertyName("max_volume_cm3")]
    public decimal MaxVolumeCm3 { get; set; }

    [JsonPropertyName("volume_fill_percentage")]
    public decimal VolumeFillPercentage { get; set; }

    [JsonPropertyName("current_weight_kg")]
    public decimal CurrentWeightKg { get; set; }

    [JsonPropertyName("max_weight_capacity_kg")]
    public decimal? MaxWeightCapacityKg { get; set; }

    [JsonPropertyName("total_item_count")]
    public int TotalItemCount { get; set; }

    public string DisplaySummary => $"{BoxQrCode} | {BoxTypeCode} | Doluluk: %{VolumeFillPercentage} ({TotalItemCount} ürün)";
}

public class StartBoxResponseDto
{
    [JsonPropertyName("box_id")]
    public int BoxId { get; set; }

    [JsonPropertyName("box_qr_code")]
    public string BoxQrCode { get; set; } = string.Empty;

    [JsonPropertyName("box_type_code")]
    public string BoxTypeCode { get; set; } = string.Empty;

    [JsonPropertyName("box_type_name")]
    public string BoxTypeName { get; set; } = string.Empty;

    [JsonPropertyName("max_volume_cm3")]
    public decimal MaxVolumeCm3 { get; set; }

    [JsonPropertyName("max_weight_capacity_kg")]
    public decimal? MaxWeightCapacityKg { get; set; }

    [JsonPropertyName("status")]
    public int Status { get; set; }

    [JsonPropertyName("status_text")]
    public string StatusText { get; set; } = string.Empty;
}

public class BoxOccupancyDto
{
    [JsonPropertyName("current_volume_cm3")]
    public decimal CurrentVolumeCm3 { get; set; }

    [JsonPropertyName("volume_fill_percentage")]
    public decimal VolumeFillPercentage { get; set; }

    [JsonPropertyName("current_weight_kg")]
    public decimal CurrentWeightKg { get; set; }

    [JsonPropertyName("weight_fill_percentage")]
    public decimal? WeightFillPercentage { get; set; }
}

public class BoxItemDetailDto
{
    [JsonPropertyName("box_item_id")]
    public long BoxItemId { get; set; }

    [JsonPropertyName("product_id")]
    public int ProductId { get; set; }

    [JsonPropertyName("product_code")]
    public string ProductCode { get; set; } = string.Empty;

    [JsonPropertyName("product_name")]
    public string ProductName { get; set; } = string.Empty;

    [JsonPropertyName("ean13")]
    public string Ean13 { get; set; } = string.Empty;

    [JsonPropertyName("quantity")]
    public int Quantity { get; set; }

    [JsonPropertyName("total_item_volume_cm3")]
    public decimal TotalItemVolumeCm3 { get; set; }

    [JsonPropertyName("total_item_weight_kg")]
    public decimal TotalItemWeightKg { get; set; }

    public string ItemSummaryLine => $"{Ean13} — {ProductName} | Adet: {Quantity} ({TotalItemVolumeCm3} cm³)";
}

public class BoxDetailsResponseDto
{
    [JsonPropertyName("box_id")]
    public int BoxId { get; set; }

    [JsonPropertyName("box_qr_code")]
    public string BoxQrCode { get; set; } = string.Empty;

    [JsonPropertyName("status")]
    public int Status { get; set; }

    [JsonPropertyName("status_description")]
    public string StatusDescription { get; set; } = string.Empty;

    [JsonPropertyName("box_type")]
    public BoxTypeDto BoxType { get; set; } = new();

    [JsonPropertyName("occupancy")]
    public BoxOccupancyDto Occupancy { get; set; } = new();

    [JsonPropertyName("items")]
    public List<BoxItemDetailDto> Items { get; set; } = new();
}

public class ProductBoxLocationDto
{
    [JsonPropertyName("box_id")]
    public int BoxId { get; set; }

    [JsonPropertyName("box_qr_code")]
    public string BoxQrCode { get; set; } = string.Empty;

    [JsonPropertyName("box_type_code")]
    public string BoxTypeCode { get; set; } = string.Empty;

    [JsonPropertyName("quantity_in_box")]
    public int QuantityInBox { get; set; }

    [JsonPropertyName("box_status")]
    public int BoxStatus { get; set; }

    public string LocationLine => $"Koli QR: {BoxQrCode} ({BoxTypeCode}) — Adet: {QuantityInBox}";
}

public class ProductInquiryResponseDto
{
    [JsonPropertyName("product_id")]
    public int ProductId { get; set; }

    [JsonPropertyName("product_code")]
    public string ProductCode { get; set; } = string.Empty;

    [JsonPropertyName("product_name")]
    public string ProductName { get; set; } = string.Empty;

    [JsonPropertyName("ean13")]
    public string Ean13 { get; set; } = string.Empty;

    [JsonPropertyName("dimensions_cm")]
    public DualAngleMeasureResponseDto DimensionsCm { get; set; } = new();

    [JsonPropertyName("unit_weight_kg")]
    public decimal? UnitWeightKg { get; set; }

    [JsonPropertyName("total_packaged_quantity")]
    public int TotalPackagedQuantity { get; set; }

    [JsonPropertyName("located_in_boxes")]
    public List<ProductBoxLocationDto> LocatedInBoxes { get; set; } = new();
}
