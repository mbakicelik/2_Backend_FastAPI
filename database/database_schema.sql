-- ============================================================================
-- Akıllı Depo / Koli Yönetim Sistemi - MSSQL (T-SQL) Veritabanı Şeması
-- ORM (app/db/models.py) ve Alembic (0001_initial_schema) ile birebir uyumludur.
-- ============================================================================

IF OBJECT_ID('dbo.Products', 'U') IS NULL
CREATE TABLE dbo.Products (
    ProductID   INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    ProductCode NVARCHAR(50)      NOT NULL UNIQUE,
    ProductName NVARCHAR(150)     NOT NULL,
    EAN13       VARCHAR(13)       NOT NULL UNIQUE,
    Width       DECIMAL(10,2)     NOT NULL,
    Height      DECIMAL(10,2)     NOT NULL,
    Length      DECIMAL(10,2)     NOT NULL,
    Volume      DECIMAL(12,2)     NOT NULL,
    Weight      DECIMAL(10,2)     NULL,
    IsActive    BIT               NOT NULL CONSTRAINT DF_Products_IsActive DEFAULT (1),
    CreatedAt   DATETIMEOFFSET    NOT NULL CONSTRAINT DF_Products_CreatedAt DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_Products_PositiveDims CHECK (Width > 0 AND Height > 0 AND Length > 0 AND Volume > 0),
    CONSTRAINT CK_Products_NonNegWeight CHECK (Weight IS NULL OR Weight >= 0)
);
GO

IF OBJECT_ID('dbo.BoxTypes', 'U') IS NULL
CREATE TABLE dbo.BoxTypes (
    BoxTypeID         INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    TypeCode          NVARCHAR(50)      NOT NULL UNIQUE,
    TypeName          NVARCHAR(100)     NOT NULL,
    Width             DECIMAL(10,2)     NOT NULL,
    Height            DECIMAL(10,2)     NOT NULL,
    Length            DECIMAL(10,2)     NOT NULL,
    MaxVolume         DECIMAL(12,2)     NOT NULL,
    MaxWeightCapacity DECIMAL(10,2)     NULL,
    IsActive          BIT               NOT NULL CONSTRAINT DF_BoxTypes_IsActive DEFAULT (1),
    CreatedAt         DATETIMEOFFSET    NOT NULL CONSTRAINT DF_BoxTypes_CreatedAt DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_BoxTypes_PositiveDims   CHECK (Width > 0 AND Height > 0 AND Length > 0 AND MaxVolume > 0),
    CONSTRAINT CK_BoxTypes_PositiveWeight CHECK (MaxWeightCapacity IS NULL OR MaxWeightCapacity > 0)
);
GO

IF OBJECT_ID('dbo.Boxes', 'U') IS NULL
CREATE TABLE dbo.Boxes (
    BoxID             INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    BoxQRCode         VARCHAR(60)       NOT NULL UNIQUE,
    BoxTypeID         INT               NOT NULL REFERENCES dbo.BoxTypes(BoxTypeID),
    CurrentVolumeUsed DECIMAL(12,2)     NOT NULL CONSTRAINT DF_Boxes_Vol DEFAULT (0.00),
    CurrentWeight     DECIMAL(10,2)     NOT NULL CONSTRAINT DF_Boxes_Wt  DEFAULT (0.00),
    Status            SMALLINT          NOT NULL CONSTRAINT DF_Boxes_Status DEFAULT (0),
    Version           INT               NOT NULL CONSTRAINT DF_Boxes_Version DEFAULT (1),
    CreatedAt         DATETIMEOFFSET    NOT NULL CONSTRAINT DF_Boxes_CreatedAt DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_Boxes_NonNegOccupancy CHECK (CurrentVolumeUsed >= 0 AND CurrentWeight >= 0),
    CONSTRAINT CK_Boxes_StatusEnum      CHECK (Status IN (0, 1, 2))
);
GO

IF OBJECT_ID('dbo.BoxItems', 'U') IS NULL
CREATE TABLE dbo.BoxItems (
    BoxItemID BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    BoxID     INT                  NOT NULL REFERENCES dbo.Boxes(BoxID) ON DELETE CASCADE,
    ProductID INT                  NOT NULL REFERENCES dbo.Products(ProductID),
    Quantity  INT                  NOT NULL,
    AddedAt   DATETIMEOFFSET       NOT NULL CONSTRAINT DF_BoxItems_AddedAt DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_BoxItems_PositiveQty CHECK (Quantity > 0),
    CONSTRAINT UQ_BoxItems_BoxProduct  UNIQUE (BoxID, ProductID)
);
GO

IF OBJECT_ID('dbo.BoxPlacements', 'U') IS NULL
CREATE TABLE dbo.BoxPlacements (
    PlacementID INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    BoxID       INT               NOT NULL REFERENCES dbo.Boxes(BoxID) ON DELETE CASCADE,
    ProductID   INT               NOT NULL REFERENCES dbo.Products(ProductID),
    X           DECIMAL(10,2)     NOT NULL,
    Y           DECIMAL(10,2)     NOT NULL,
    Z           DECIMAL(10,2)     NOT NULL,
    W           DECIMAL(10,2)     NOT NULL,
    L           DECIMAL(10,2)     NOT NULL,
    H           DECIMAL(10,2)     NOT NULL
);
GO

IF OBJECT_ID('dbo.AuditLogs', 'U') IS NULL
CREATE TABLE dbo.AuditLogs (
    AuditID     BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    EntityType  VARCHAR(50)          NOT NULL,
    EntityKey   VARCHAR(100)         NOT NULL,
    Action      VARCHAR(50)          NOT NULL,
    DetailsJson NVARCHAR(MAX)        NULL,
    CreatedAt   DATETIMEOFFSET       NOT NULL CONSTRAINT DF_AuditLogs_CreatedAt DEFAULT (SYSUTCDATETIME())
);
GO

CREATE INDEX IX_BoxItems_BoxID_Covering
    ON dbo.BoxItems (BoxID) INCLUDE (ProductID, Quantity, AddedAt);
GO

CREATE INDEX IX_BoxItems_ProductID_Covering
    ON dbo.BoxItems (ProductID) INCLUDE (BoxID, Quantity, AddedAt);
GO

-- Canlı doluluk görünümü (hayalet hacmi önler)
CREATE OR ALTER VIEW dbo.vw_BoxOccupancyDetails AS
SELECT
    b.BoxID,
    b.BoxQRCode,
    b.Status,
    bt.TypeCode,
    bt.MaxVolume,
    bt.MaxWeightCapacity,
    COALESCE(SUM(p.Volume * bi.Quantity), 0.00) AS CalculatedVolumeUsed,
    COALESCE(SUM(COALESCE(p.Weight, 0.00) * bi.Quantity), 0.00) AS CalculatedWeight,
    COALESCE(SUM(bi.Quantity), 0) AS TotalItemCount
FROM dbo.Boxes b
INNER JOIN dbo.BoxTypes bt ON bt.BoxTypeID = b.BoxTypeID
LEFT JOIN dbo.BoxItems bi ON bi.BoxID = b.BoxID
LEFT JOIN dbo.Products p  ON p.ProductID = bi.ProductID
GROUP BY b.BoxID, b.BoxQRCode, b.Status, bt.TypeCode, bt.MaxVolume, bt.MaxWeightCapacity;
GO

CREATE OR ALTER VIEW dbo.vw_ProductBoxLocations AS
SELECT
    p.ProductID,
    p.ProductCode,
    p.ProductName,
    p.EAN13,
    b.BoxID,
    b.BoxQRCode,
    bt.TypeCode AS BoxTypeCode,
    b.Status AS BoxStatus,
    bi.Quantity,
    bi.AddedAt
FROM dbo.BoxItems bi
INNER JOIN dbo.Products p  ON p.ProductID = bi.ProductID
INNER JOIN dbo.Boxes b     ON b.BoxID = bi.BoxID
INNER JOIN dbo.BoxTypes bt ON bt.BoxTypeID = b.BoxTypeID;
GO

CREATE OR ALTER PROCEDURE dbo.sp_AddProductToBox
    @BoxQRCode VARCHAR(60),
    @EAN13     VARCHAR(13),
    @Quantity  INT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    IF @Quantity <= 0
        THROW 50001, 'Eklenecek adet 0''dan büyük olmalıdır.', 1;

    BEGIN TRAN;
        DECLARE @BoxID INT, @Status SMALLINT, @MaxVol DECIMAL(12,2), @MaxWt DECIMAL(10,2);
        SELECT @BoxID = b.BoxID, @Status = b.Status, @MaxVol = bt.MaxVolume, @MaxWt = bt.MaxWeightCapacity
        FROM dbo.Boxes b WITH (UPDLOCK, ROWLOCK)
        INNER JOIN dbo.BoxTypes bt ON bt.BoxTypeID = b.BoxTypeID
        WHERE b.BoxQRCode = @BoxQRCode;

        IF @BoxID IS NULL THROW 50002, 'Koli bulunamadı.', 1;
        IF @Status <> 0   THROW 50003, 'Yalnızca açık kolilere ürün eklenebilir.', 1;

        DECLARE @ProductID INT, @ProdVol DECIMAL(12,2), @ProdWt DECIMAL(10,2);
        SELECT @ProductID = ProductID, @ProdVol = Volume, @ProdWt = COALESCE(Weight, 0.00)
        FROM dbo.Products WHERE EAN13 = @EAN13;
        IF @ProductID IS NULL THROW 50004, 'Ürün bulunamadı.', 1;

        DECLARE @CurrVol DECIMAL(12,2), @CurrWt DECIMAL(10,2);
        SELECT
            @CurrVol = COALESCE(SUM(p.Volume * bi.Quantity), 0.00),
            @CurrWt  = COALESCE(SUM(COALESCE(p.Weight, 0.00) * bi.Quantity), 0.00)
        FROM dbo.BoxItems bi
        INNER JOIN dbo.Products p ON p.ProductID = bi.ProductID
        WHERE bi.BoxID = @BoxID;

        DECLARE @NewVol DECIMAL(12,2) = @CurrVol + (@ProdVol * @Quantity);
        DECLARE @NewWt  DECIMAL(10,2) = @CurrWt  + (@ProdWt  * @Quantity);

        IF @NewVol > (@MaxVol * 0.90) THROW 50005, 'Koli pratik hacim sınırı (%90) aşılıyor.', 1;
        IF @MaxWt IS NOT NULL AND @NewWt > @MaxWt THROW 50006, 'Koli ağırlık kapasitesi aşılıyor.', 1;

        IF EXISTS (SELECT 1 FROM dbo.BoxItems WHERE BoxID = @BoxID AND ProductID = @ProductID)
            UPDATE dbo.BoxItems SET Quantity = Quantity + @Quantity, AddedAt = SYSUTCDATETIME()
            WHERE BoxID = @BoxID AND ProductID = @ProductID;
        ELSE
            INSERT INTO dbo.BoxItems (BoxID, ProductID, Quantity) VALUES (@BoxID, @ProductID, @Quantity);

        UPDATE dbo.Boxes
        SET CurrentVolumeUsed = @NewVol, CurrentWeight = @NewWt, Version = Version + 1
        WHERE BoxID = @BoxID;
    COMMIT TRAN;
END;
GO

CREATE OR ALTER PROCEDURE dbo.sp_RemoveProductFromBox
    @BoxQRCode        VARCHAR(60),
    @EAN13            VARCHAR(13),
    @QuantityToRemove INT = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    BEGIN TRAN;
        DECLARE @BoxID INT, @Status SMALLINT;
        SELECT @BoxID = BoxID, @Status = Status
        FROM dbo.Boxes WITH (UPDLOCK, ROWLOCK)
        WHERE BoxQRCode = @BoxQRCode;

        IF @BoxID IS NULL THROW 50002, 'Koli bulunamadı.', 1;
        IF @Status <> 0   THROW 50007, 'Mühürlü veya sevk edilmiş koliden ürün çıkarılamaz.', 1;

        DECLARE @ProductID INT, @CurrQty INT;
        SELECT @ProductID = ProductID FROM dbo.Products WHERE EAN13 = @EAN13;
        SELECT @CurrQty = Quantity FROM dbo.BoxItems WHERE BoxID = @BoxID AND ProductID = @ProductID;
        IF @CurrQty IS NULL THROW 50008, 'Ürün kolide bulunamadı.', 1;

        DECLARE @Rem INT = COALESCE(@QuantityToRemove, @CurrQty);
        IF @Rem <= 0 OR @Rem > @CurrQty THROW 50009, 'Geçersiz eksiltme adedi.', 1;

        IF @Rem = @CurrQty
            DELETE FROM dbo.BoxItems WHERE BoxID = @BoxID AND ProductID = @ProductID;
        ELSE
            UPDATE dbo.BoxItems SET Quantity = Quantity - @Rem WHERE BoxID = @BoxID AND ProductID = @ProductID;

        DECLARE @NewVol DECIMAL(12,2), @NewWt DECIMAL(10,2);
        SELECT
            @NewVol = COALESCE(SUM(p.Volume * bi.Quantity), 0.00),
            @NewWt  = COALESCE(SUM(COALESCE(p.Weight, 0.00) * bi.Quantity), 0.00)
        FROM dbo.BoxItems bi
        INNER JOIN dbo.Products p ON p.ProductID = bi.ProductID
        WHERE bi.BoxID = @BoxID;

        UPDATE dbo.Boxes
        SET CurrentVolumeUsed = @NewVol, CurrentWeight = @NewWt, Version = Version + 1
        WHERE BoxID = @BoxID;
    COMMIT TRAN;
END;
GO
