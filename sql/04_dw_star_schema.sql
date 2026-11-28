USE BankingDW;
GO

CREATE TABLE dw.Dim_Date (
	DateKey INT PRIMARY KEY,
	FullDate DATE NOT NULL UNIQUE,
	[Year] SMALLINT NOT NULL,
	[Quarter] TINYINT NOT NULL,
	[Month] TINYINT NOT NULL,
	MonthName NVARCHAR(20) NOT NULL,
	[Day] TINYINT NOT NULL,
	DayOfWeek TINYINT NOT NULL,
	DayName NVARCHAR(20) NOT NULL,
	IsWeekend BIT NOT NULL
);
GO

CREATE TABLE dw.Dim_Customer (
	CustomerKey INT IDENTITY(1,1) PRIMARY KEY,
	CustomerID VARCHAR(20) NOT NULL,
	FullName NVARCHAR(150) NOT NULL, 
	TaxID VARCHAR(20) NOT NULL,
	Segment NVARCHAR(50) NOT NULL, 
	RiskTier VARCHAR(20) NOT NULL,
	City NVARCHAR(80) NOT NULL, 
	District NVARCHAR(80) NOT NULL,
	ValidFrom DATE NOT NULL, 
	ValidTo DATE NOT NULL DEFAULT '9999-12-31', 
	IsCurrent BIT NOT NULL DEFAULT 1
);
GO

CREATE TABLE dw.Dim_Account (
	AccountKey INT IDENTITY(1,1) PRIMARY KEY,
	AccountID VARCHAR(20) NOT NULL UNIQUE,
	IBAN VARCHAR(34) NOT NULL, 
	CustomerID VARCHAR(20) NOT NULL,
	AccountType NVARCHAR(40) NOT NULL, 
	Currency CHAR(3) NOT NULL,
	BranchCode VARCHAR(10) NOT NULL, 
	Status VARCHAR(20) NOT NULL,
	OpenedDate DATE NOT NULL, 
	LastUpdated DATETIME2(3) NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

CREATE TABLE dw.Dim_OperationType (
	OperationTypeKey INT IDENTITY(1,1) PRIMARY KEY,
	OperationCode VARCHAR(20) NOT NULL, 
	OperationName NVARCHAR(80) NOT NULL,  
	Direction VARCHAR(10) NOT NULL CHECK (Direction IN ('CREDIT', 'DEBIT')),
	Channel VARCHAR(20) NOT NULL,
	CONSTRAINT UQ_Dim_OperationType UNIQUE (OperationCode, Channel)
);
GO

INSERT INTO dw.Dim_OperationType (OperationCode, OperationName, Direction, Channel)
VALUES
	('SAL_CREDIT', N'Crédito Ordenado', 'CREDIT', 'TRANSFER'),
	('TRF_IN', N'Transferência Recebida', 'CREDIT', 'TRANSFER'),
	('MBW_IN', N'MB WAY Recebido', 'CREDIT', 'MBWAY'),
	('DEP_CASH', N'Depósito Numerário', 'CREDIT', 'ATM'),
	('TRF_OUT', N'Transferência Enviada', 'DEBIT', 'TRANSFER'),
	('MBW_OUT', N'MB WAY Enviado', 'DEBIT', 'MBWAY'),
	('POS_PURCH', N'Compra Cartão (TPA)', 'DEBIT', 'CARD'),
	('ATM_WDL', N'Levantamento Multibanco', 'DEBIT', 'ATM'),
	('DD_UTIL', N'Débito Direto', 'DEBIT', 'DIRECT_DEBIT');
GO

CREATE TABLE dw.Fact_Transactions (
	TransactionKey BIGINT IDENTITY(1,1) PRIMARY KEY,
	TransactionID VARCHAR(30) NOT NULL UNIQUE,
	BatchID INT NOT NULL,
	DateKey INT NOT NULL, 
	CustomerKey INT NOT NULL, 
	AccountKey INT NOT NULL, 
	OperationTypeKey INT NOT NULL,
	Amount DECIMAL(18,2) NOT NULL, 
	SignedAmount DECIMAL(18,2) NOT NULL, 
	FeeAmount DECIMAL(18,2) NOT NULL,
	TransactionTimestamp DATETIME2(3) NOT NULL, 
	Status VARCHAR(20) NOT NULL,
	CONSTRAINT FK_Fact_Transactions_Dim_Date
		FOREIGN KEY (DateKey) REFERENCES dw.Dim_Date(DateKey),
	CONSTRAINT FK_Fact_Transactions_Dim_Customer
		FOREIGN KEY (CustomerKey) REFERENCES dw.Dim_Customer(CustomerKey),
	CONSTRAINT FK_Fact_Transactions_Dim_Account
		FOREIGN KEY (AccountKey) REFERENCES dw.Dim_Account(AccountKey),
	CONSTRAINT FK_Fact_Transactions_Dim_OperationType
		FOREIGN KEY (OperationTypeKey) REFERENCES dw.Dim_OperationType(OperationTypeKey)
);
GO

CREATE TABLE dw.Fact_DailyBalance (
	DateKey INT NOT NULL,
	AccountKey INT NOT NULL,
	CustomerKey INT NOT NULL,
	TotalCredits DECIMAL(18,2) NOT NULL, 
	TotalDebits DECIMAL(18,2) NOT NULL, 
	TotalFees DECIMAL(18,2) NOT NULL,
	DailyNetFlow DECIMAL(18,2) NOT NULL, 
	TransactionCount INT NOT NULL, 
	ClosingBalance DECIMAL(18,2) NOT NULL,
	CONSTRAINT PK_Fact_DailyBalance PRIMARY KEY (DateKey, AccountKey),
	CONSTRAINT FK_Fact_DailyBalance_Dim_Date
		FOREIGN KEY (DateKey) REFERENCES dw.Dim_Date(DateKey),
	CONSTRAINT FK_Fact_DailyBalance_Dim_Customer
		FOREIGN KEY (CustomerKey) REFERENCES dw.Dim_Customer(CustomerKey),
	CONSTRAINT FK_Fact_DailyBalance_Dim_Account
		FOREIGN KEY (AccountKey) REFERENCES dw.Dim_Account(AccountKey)
);
GO