USE BankingDW;
GO

SELECT * 
FROM audit.vw_ETL_Health_Summary;

SELECT * 
FROM audit.vw_Open_Incidents;

SELECT TOP 20 * 
FROM dw.vw_Monthly_KPIs ORDER BY [Year], [Month];

SELECT CustomerID, Segment, City, ValidFrom, ValidTo, IsCurrent
FROM dw.Dim_Customer
WHERE CustomerID IN ('CUST0001', 'CUST0002', 'CUST0003', 'CUST0004', 'CUST0005')
ORDER BY CustomerID, ValidFrom;