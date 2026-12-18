using Proofline;

_ = new CoverageUploadRequest { Reports = [] };
_ = new RunNowRequest { Mode = "TYPO" };
_ = new AskCodebaseArgs { Question = 123, Repository = "app" };
string Wrong(ExportPage page) => page.TypedRows()[0].ReviewsExportRow!.DatasetVersion;
