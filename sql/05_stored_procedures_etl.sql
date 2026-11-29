USE BankingDW;
GO

CREATE OR ALTER PROCEDURE dw.sp_Load_Dim_Date
	@StartDate DATE,
	@EndDate DATE
AS
BEGIN
	SET NOCOUNT ON;

	DECLARE @CurrentDate DATE = @StartDate;

	WHILE @CurrentDate <= @EndDate
	BEGIN
		DECLARE @DateKey INT = CONVERT(INT, CONVERT(CHAR(8), @CurrentDate, 112));

		IF NOT EXISTS (SELECT 1 FROM dw.Dim_Date WHERE DateKey = @DateKey)
		BEGIN
			INSERT INTO dw.Dim_Date (
				DateKey, FullDate, [Year], [Quarter], [Month],
				MonthName, [Day], DayOfWeek, DayName, IsWeekend
			)
			VALUES (
				@DateKey,
				@CurrentDate,
				YEAR(@CurrentDate),
				DATEPART(QUARTER, @CurrentDate),
				MONTH(@CurrentDate),
				DATENAME(MONTH, @CurrentDate),
				DAY(@CurrentDate),
				DATEPART(WEEKDAY, @CurrentDate),
				DATENAME(WEEKDAY, @CurrentDate),
				CASE WHEN DATEPART(WEEKDAY, @CurrentDate) IN (1, 7) THEN 1 ELSE 0 END
			);
		END;

		SET @CurrentDate = DATEADD(DAY, 1, @CurrentDate);
	END;
END;
GO

CREATE OR ALTER PROCEDURE dw.sp_Load_Dim_Customer_SCD2
AS
BEGIN
	SET NOCOUNT ON;
	SET XACT_ABORT ON;

	BEGIN TRAN;

	-- 1. Close current version if Segment, RiskTier, City, or District changed
	UPDATE tgt
	SET tgt.ValidTo = DATEADD(DAY, -1, src.UpdatedDate),
		tgt.IsCurrent = 0
	FROM dw.Dim_Customer tgt
	INNER JOIN stg.Customers src
		ON tgt.CustomerID = src.CustomerID
		AND tgt.IsCurrent = 1
	WHERE tgt.Segment <> src.Segment
		OR tgt.RiskTier <> src.RiskTier
		OR tgt.City <> src.City
		OR tgt.District <> src.District;

	-- 2. Insert new customers + new versions of the records closed above
	INSERT INTO dw.Dim_Customer (
		CustomerID, FullName, TaxID, Segment, RiskTier,
		City, District, ValidFrom, ValidTo, IsCurrent
	)
	SELECT
		src.CustomerID,
		src.FullName,
		src.TaxID,
		src.Segment,
		src.RiskTier,
		src.City,
		src.District,
		src.UpdatedDate,
		'9999-12-31',
		1
	FROM stg.Customers src
	WHERE NOT EXISTS (
		SELECT 1
		FROM dw.Dim_Customer tgt
		WHERE tgt.CustomerID = src.CustomerID
			AND tgt.IsCurrent = 1
	);

	COMMIT TRAN;
END;
GO

CREATE OR ALTER PROCEDURE dw.sp_Load_Dim_Account
AS
BEGIN
	SET NOCOUNT ON;

	-- MERGE compares target (dw) against source (stg) by AccountID
	MERGE dw.Dim_Account AS tgt
	USING stg.Accounts AS src
		ON tgt.AccountID = src.AccountID
	-- If account exists and Status, BranchCode, or AccountType changed, update (SCD Type 1)
	WHEN MATCHED AND (
		tgt.Status <> src.Status
		OR tgt.BranchCode <> src.BranchCode
		OR tgt.AccountType <> src.AccountType
	) THEN
		UPDATE SET
			tgt.Status = src.Status,
			tgt.BranchCode = src.BranchCode,
			tgt.AccountType = src.AccountType,
			tgt.LastUpdated = SYSUTCDATETIME()
	-- If account does not exist in DW yet, insert it
	WHEN NOT MATCHED BY TARGET THEN
		INSERT (AccountID, IBAN, CustomerID, AccountType, Currency, BranchCode, Status, OpenedDate)
		VALUES (src.AccountID, src.IBAN, src.CustomerID, src.AccountType, src.Currency, src.BranchCode, src.Status, src.OpenedDate);
END;
GO

CREATE OR ALTER PROCEDURE dw.sp_Load_Fact_Transactions
	@BatchID INT,
	@RowsInserted INT OUTPUT -- Returns how many rows were loaded into the DW
AS
BEGIN
	SET NOCOUNT ON;
	SET @RowsInserted = 0;

	-- 1. If a staging transaction cannot resolve Account, Customer, or OperationType in DW,
	--    log the incident to audit.ETL_Error_Rows instead of failing the batch
	INSERT INTO audit.ETL_Error_Rows (BatchID, TableName, RecordIdentifier, ErrorRule, ErrorDetail, RawPayLoad)
	SELECT
		@BatchID,
		N'stg.Transactions',
		t.TransactionID,
		N'FK_RESOLUTION_FAILED',
		N'Could not resolve AccountKey, CustomerKey, or OperationTypeKey.',
		CONCAT('AccountID=', t.AccountID, ';Op=', t.OperationCode, ';Channel=', t.Channel, ';Amount=', t.Amount)
	FROM stg.Transactions t
	LEFT JOIN dw.Dim_Account a ON t.AccountID = a.AccountID
	LEFT JOIN dw.Dim_Customer c ON a.CustomerID = c.CustomerID AND c.IsCurrent = 1
	LEFT JOIN dw.Dim_OperationType o ON t.OperationCode = o.OperationCode AND t.Channel = o.Channel
	WHERE a.AccountKey IS NULL
		OR c.CustomerKey IS NULL
		OR o.OperationTypeKey IS NULL;

	-- 2. Insert only valid transactions that do not already exist in Fact_Transactions
	INSERT INTO dw.Fact_Transactions (
		TransactionID, BatchID, DateKey, CustomerKey, AccountKey, OperationTypeKey,
		Amount, SignedAmount, FeeAmount, TransactionTimestamp, Status
	)
	SELECT
		t.TransactionID,
		@BatchID,
		CONVERT(INT, CONVERT(CHAR(8), CAST(t.TransactionTimestamp AS DATE), 112)) AS DateKey, -- Convert date to YYYYMMDD
		c.CustomerKey,
		a.AccountKey,
		o.OperationTypeKey,
		t.Amount,
		CASE WHEN o.Direction = 'CREDIT' THEN t.Amount ELSE -t.Amount END AS SignedAmount, -- + for credit, - for debit
		t.FeeAmount,
		t.TransactionTimestamp,
		t.Status
	FROM stg.Transactions t
	INNER JOIN dw.Dim_Account a ON t.AccountID = a.AccountID
	INNER JOIN dw.Dim_Customer c ON a.CustomerID = c.CustomerID AND c.IsCurrent = 1
	INNER JOIN dw.Dim_OperationType o ON t.OperationCode = o.OperationCode AND t.Channel = o.Channel
	WHERE NOT EXISTS (
		SELECT 1 FROM dw.Fact_Transactions f WHERE f.TransactionID = t.TransactionID
	);

	-- Store the number of rows inserted in this batch
	SET @RowsInserted = @@ROWCOUNT;
END;
GO

CREATE OR ALTER PROCEDURE dw.sp_Load_Fact_DailyBalance
AS
BEGIN
	SET NOCOUNT ON;
	SET XACT_ABORT ON;

	BEGIN TRAN;

	-- Recalculate daily balances from completed transactions
	TRUNCATE TABLE dw.Fact_DailyBalance;

	-- CTE: aggregate daily movements per account
	WITH DailyAgg AS (
		SELECT
			f.DateKey,
			f.AccountKey,
			MAX(f.CustomerKey) AS CustomerKey,
			SUM(CASE WHEN f.SignedAmount > 0 THEN f.SignedAmount ELSE 0 END) AS TotalCredits,
			SUM(CASE WHEN f.SignedAmount < 0 THEN ABS(f.SignedAmount) ELSE 0 END) AS TotalDebits,
			SUM(f.FeeAmount) AS TotalFees,
			SUM(f.SignedAmount - f.FeeAmount) AS DailyNetFlow,
			COUNT(*) AS TransactionCount
		FROM dw.Fact_Transactions f
		WHERE f.Status = 'COMPLETED'
		GROUP BY f.DateKey, f.AccountKey
	)
	INSERT INTO dw.Fact_DailyBalance (
		DateKey, AccountKey, CustomerKey, TotalCredits, TotalDebits,
		TotalFees, DailyNetFlow, TransactionCount, ClosingBalance
	)
	SELECT
		DateKey,
		AccountKey,
		CustomerKey,
		TotalCredits,
		TotalDebits,
		TotalFees,
		DailyNetFlow,
		TransactionCount,
		-- Window Function: running cumulative sum of DailyNetFlow per account ordered by date
		SUM(DailyNetFlow) OVER (
			PARTITION BY AccountKey
			ORDER BY DateKey
			ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
		) AS ClosingBalance
	FROM DailyAgg;

	COMMIT TRAN;
END;
GO