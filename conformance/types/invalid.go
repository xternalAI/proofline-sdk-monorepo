package consumer

import sdk "github.com/prooflinedev/sdk-go"

var text = "FULL"
var mode = sdk.RunNowRequest{Mode: &text}
var args = sdk.AskCodebaseArgs{Question: 123}
var wrong string = sdk.ReviewsExportRow{}.DatasetVersion
