USE BankingDW;
GO

-- 1. Denormalized analytical view for Power BI transaction exploration
CREATE OR ALTER VIEW dw.vw_Transactions_Analytics
AS
SELECT
	f.TransactionKey,
	f.TransactionID,
	d.FullDate,
	d.[Year],
	d.[Quarter],
	d.[Month],
	d.MonthName,
	d.IsWeekend,
	c.CustomerID,
	c.FullName AS CustomerName,
	c.Segment AS CustomerSegment,
	c.RiskTier,
	c.City,
	c.District,
	a.AccountID,
	a.AccountType,
	a.BranchCode,
	o.OperationCode,
	o.OperationName,
	o.Direction,
	o.Channel,
	f.Amount,
	f.SignedAmount,
	f.FeeAmount,
	f.Status AS TransactionStatus,
	f.TransactionTimestamp
FROM dw.Fact_Transactions f
INNER JOIN dw.Dim_Date d ON f.DateKey = d.DateKey
INNER JOIN dw.Dim_Customer c ON f.CustomerKey = c.CustomerKey
INNER JOIN dw.Dim_Account a ON f.AccountKey = a.AccountKey
INNER JOIN dw.Dim_OperationType o ON f.OperationTypeKey = o.OperationTypeKey;
GO

-- 2. Monthly banking KPIs by customer segment (inflows, outflows, fees, active accounts)
CREATE OR ALTER VIEW dw.vw_Monthly_KPIs
AS
SELECT
	d.[Year],
	d.[Month],
	d.MonthName,
	c.Segment AS CustomerSegment,
	COUNT(DISTINCT f.AccountKey) AS ActiveAccounts,
	COUNT(*) AS TotalTransactions,
	SUM(CASE WHEN o.Direction = 'CREDIT' THEN f.Amount ELSE 0 END) AS TotalInflows,
	SUM(CASE WHEN o.Direction = 'DEBIT' THEN f.Amount ELSE 0 END) AS TotalOutflows,
	SUM(f.SignedAmount) AS NetCashFlow,
	SUM(f.FeeAmount) AS TotalFeeRevenue,
	AVG(f.Amount) AS AvgTicketAmount
FROM dw.Fact_Transactions f
INNER JOIN dw.Dim_Date d ON f.DateKey = d.DateKey
INNER JOIN dw.Dim_Customer c ON f.CustomerKey = c.CustomerKey
INNER JOIN dw.Dim_OperationType o ON f.OperationTypeKey = o.OperationTypeKey
WHERE f.Status = 'COMPLETED'
GROUP BY d.[Year], d.[Month], d.MonthName, c.Segment;
GO

-- 3. ETL operational health summary (batch duration and rejection rate)
CREATE OR ALTER VIEW audit.vw_ETL_Health_Summary
AS
SELECT
	b.BatchID,
	b.BatchName,
	b.SourceFile,
	b.StartedAt,
	b.EndedAt,
	DATEDIFF(SECOND, b.StartedAt, ISNULL(b.EndedAt, SYSUTCDATETIME())) AS DurationSeconds,
	b.Status,
	b.RowsExtracted,
	b.RowsValid,
	b.RowsRejected,
	b.RowsLoadedDW,
	CASE
		WHEN b.RowsExtracted = 0 THEN 0.0
		ELSE CAST(b.RowsRejected * 100.0 / b.RowsExtracted AS DECIMAL(5,2))
	END AS RejectionRatePct,
	b.ErrorMessage
FROM audit.ETL_Batch_Log b;
GO

-- 4. Open data quality incidents pending investigation or resolution
CREATE OR ALTER VIEW audit.vw_Open_Incidents
AS
SELECT
	e.ErrorID,
	e.BatchID,
	b.BatchName,
	e.TableName,
	e.RecordIdentifier,
	e.ErrorRule,
	e.ErrorDetail,
	e.DetectedAt,
	e.ResolutionStatus
FROM audit.ETL_Error_Rows e
INNER JOIN audit.ETL_Batch_Log b ON e.BatchID = b.BatchID
WHERE e.ResolutionStatus IN (N'OPEN', N'INVESTIGATING');
GO