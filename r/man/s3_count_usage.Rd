\name{s3_count_usage}
\alias{s3_count_usage}
\title{Say whether S3 may count your finished runs}
\description{
The usage counter is off unless you switch it on. When it is on, every finished
\code{\link{s3_run}} downloads one tiny file from S3's GitHub page, and GitHub
counts the downloads. No name, file, papers or settings are sent; as with any
website, GitHub sees the internet address of the computer. The public total
shows that S3 is used.
}
\usage{
s3_count_usage(allow = NULL)
}
\arguments{
  \item{allow}{\code{TRUE} or \code{FALSE} to store your answer; \code{NULL}
    to see the current one.}
}
\value{\code{TRUE} or \code{FALSE}, or \code{NA} when you have not decided yet
  (nothing is counted then).}
\examples{
\dontrun{
s3_count_usage(TRUE)
s3_count_usage()
}
}
