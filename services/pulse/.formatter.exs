[
  inputs: ["{mix,.formatter}.exs", "{config,lib,test,bench,priv}/**/*.{ex,exs}"],
  import_deps: [:ecto_sql, :plug, :stream_data],
  line_length: 120
]
